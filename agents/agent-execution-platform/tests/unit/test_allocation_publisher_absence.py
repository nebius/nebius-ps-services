"""Synthetic enrollment and transaction controls. No authority or SQL effects."""

import asyncio
import pickle
from dataclasses import replace
from types import SimpleNamespace

import pytest
from tests.unit.test_allocation_publisher_source import exercise, read
from tests.unit.test_allocation_publisher_source import rig as rig
from tests.unit.test_allocation_publisher_source import session as session
from tests.unit.test_budget_allocation_publication import registered
from tests.unit.test_c10_tail_transitions import History

from ai_support.deployment_control import budget_allocation_publication as publication
from ai_support.deployment_control import c10_source_footprint as census
from ai_support.domain_budgets import c10_tail_storage as storage
from ai_support.domain_budgets.c10_tail_records import C10Operation
from ai_support.domain_budgets.enrollment_records import EnrollmentCommand, encode


def _evidence():
    h = History(source=dict(rows=0, bytes=0, sha256="f" * 64))
    request = C10Operation(h.operations[0]).record["request"]
    command = EnrollmentCommand(encode(request))
    stored = storage._StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails))
    source = census._CurrentSourceFootprint(
        "f" * 64, tuple((k, 0) for k in census._NAMES), 0, tuple((k, ()) for k in census._NAMES)
    )
    return h.authority, command, stored, source


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "missing",
        "tamper",
        "missing-tail",
        "extra-operation",
        "foreign-request",
        "fingerprint",
        "truncated",
        "out-of-order",
        "nonzero",
        "unreported",
        "bytes",
    ],
)
def test_original_history_and_full_accounting_join(fault):
    from ai_support.deployment_control import allocation_publisher_absence as absence

    authority, command, stored, source = _evidence()
    if fault == "missing":
        stored = replace(stored, head=None)
    elif fault == "tamper":
        stored = replace(stored, head=stored.head + b" ")
    elif fault == "missing-tail":
        stored = replace(stored, tails=())
    elif fault == "extra-operation":
        stored = replace(stored, operations=stored.operations * 2)
    elif fault == "foreign-request":
        command = EnrollmentCommand(encode(command.record | {"authority_sha256": "4" * 64}))
    elif fault == "fingerprint":
        source = replace(source, source_sha256="3" * 64)
    elif fault == "truncated":
        source = replace(source, row_counts=source.row_counts[:-1])
    elif fault == "out-of-order":
        source = replace(source, rows=source.rows[::-1])
    elif fault == "nonzero":
        source = replace(source, row_counts=((source.row_counts[0][0], 1), *source.row_counts[1:]))
    elif fault == "unreported":
        source = replace(
            source, rows=((source.rows[0][0], ((b"key", "a" * 64, 1),)), *source.rows[1:])
        )
    elif fault == "bytes":
        source = replace(source, source_bytes=1)
    if fault == "ok":
        assert absence._match_genesis(authority, command, stored, source) is None
    else:
        with pytest.raises(ValueError):
            absence._match_genesis(authority, command, stored, source)


@pytest.mark.parametrize("relation", [k for k in census._NAMES if k.startswith("aep.budget_")])
def test_any_partial_domain_row_refuses_even_with_matching_history(relation):
    from ai_support.deployment_control import allocation_publisher_absence as absence

    authority, command, stored, source = _evidence()
    h = History(source=dict(rows=1, bytes=1, sha256="f" * 64))
    source = replace(
        source,
        source_bytes=1,
        rows=tuple((k, ((b"key", "a" * 64, 1),) if k == relation else ()) for k in census._NAMES),
        row_counts=tuple((k, int(k == relation)) for k in census._NAMES),
    )
    stored = storage._StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails))
    with pytest.raises(ValueError):
        absence._match_genesis(h.authority, command, stored, source)


@pytest.mark.parametrize(
    "fault",
    ["ok", "late-loss", "changed-command", "revoked", "changed-original", "copied", "expired"],
)
def test_abort_proof_is_single_use_and_cannot_escape_its_own_transaction(rig, monkeypatch, fault):
    from ai_support.deployment_control import allocation_publisher_absence as absence

    original = publication._reconcile_current
    captured = []
    checked = []

    def inspect(lease, raw):
        if not captured:
            captured.append(publication._start_attempt(lease, raw))
            return b"first"
        proof = original(lease, raw)
        if fault == "revoked":
            return proof
        checked.append(proof)
        with pytest.raises(TypeError):
            pickle.dumps(proof)
        if fault == "expired":
            return b"exit"
        if fault == "late-loss":
            rig.held = False
        if fault == "changed-command":
            raw += b" "
        if fault == "changed-original":
            rig.funding = SimpleNamespace(raw=rig.funding.raw)
        if fault == "copied":
            proof = replace(proof)
        absence._consume(lease, raw, proof)
        with pytest.raises(ValueError):
            absence._consume(lease, raw, proof)
        with pytest.raises(ValueError):
            original(lease, raw)
        return b"observed"

    monkeypatch.setattr(publication, "_reconcile_current", inspect)
    monkeypatch.setattr(absence, "_verify_genesis", lambda lease: None)

    async def scenario(data):
        assert await read(data) == b"first"
        data.status = "aborted"
        data.snapshot = registered().snapshot if fault != "revoked" else data.snapshot
        if fault in ("ok", "expired"):
            assert await read(data) in (b"observed", b"exit")
        elif fault == "revoked":
            assert await read(data) == rig.receipt
            assert not checked
        else:
            with pytest.raises(ValueError):
                await read(data)

    asyncio.run(exercise(rig, scenario))
    assert not absence._PROOFS and rig.events.count("begin") == 2
    if checked:
        with pytest.raises(ValueError):
            absence._consume(checked[0].lease, rig.command, checked[0])


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "catalog",
        "head",
        "aggregate",
        "operations",
        "key",
        "sequence",
        "extra",
        "tail",
        "gate",
        "activation",
        "confirmed",
        "readback-swap",
        "readback-source",
        "readback-hash",
        "ack-operation",
        "ack-receipt",
        "ack-tail",
        "ack-head",
        "substituted-genesis",
        "purpose",
        "command",
        "identity",
        "owner",
        "lost",
        "changed",
    ],
)
def test_protected_enrollment_and_bounded_database_census(monkeypatch, fault):
    from types import SimpleNamespace

    from tests.unit.test_allocation_current_custody import authority as joint_record

    from ai_support.deployment_control import allocation_current_custody_records as custody
    from ai_support.deployment_control import allocation_publisher_absence as absence
    from ai_support.deployment_control import installation_database_io as inputs
    from ai_support.domain_budgets import c10_tail_schema
    from ai_support.domain_budgets.enrollment_records import digest, encode

    auth, cmd, stored, source = _evidence()
    contents = custody.authority(joint_record())
    for k in ("identity", "global_policy_sha256", "window_id", "window_start", "window_end"):
        contents[k] = auth.record[k]
    contents["assembly"]["intent_sha256"] = "a" * 64
    app = contents["domains"]["application_db"]
    app.update({k: auth.record[k] for k in app if k in auth.record})
    app.update(
        enrollment_authority_sha256=auth.digest,
        enrollment_command_sha256=digest(cmd.canonical_bytes),
    )
    if fault == "purpose":
        app["enrollment_authority_sha256"] = "0" * 64
    elif fault == "command":
        app["enrollment_command_sha256"] = "0" * 64
    elif fault == "identity":
        contents["identity"]["deployment_id"] = "other"
    retained = encode(contents)
    gate = custody.make(
        "head", digest(retained), state="closed" if fault == "gate" else "open", revision=1
    )
    checks = []

    def recheck():
        if fault == "changed" and checks:
            raise ValueError("substitution")
        checks.append(True)

    original = SimpleNamespace(_owner=object(), recheck=recheck, record=auth)
    from ai_support.deployment_control import allocation_assembly_records as records
    from ai_support.domain_budgets.c10_tail_records import C10Head

    # The original assembly acknowledged a specific enrolled history.
    approved = stored
    if fault == "substituted-genesis":
        prior = History(source=dict(rows=0, bytes=0, sha256="c" * 64))
        assert prior.authority.digest == auth.digest
        assert C10Operation(prior.operations[0]).record["request"] == cmd.record
        approved = storage._StoredC10(prior.plan.head, tuple(prior.operations), tuple(prior.tails))
    head = C10Head(approved.head).record
    ack = records.acknowledgment(
        dict(
            format="aep.allocation-assembly-ack.v1",
            intent_sha256="a" * 64,
            domain="application_db",
            authority_sha256=auth.digest,
            command_sha256=digest(cmd.canonical_bytes),
            operation_sha256=digest(approved.operations[0]),
            receipt_sha256=digest(encode(C10Operation(approved.operations[0]).record["receipt"])),
            head_sha256=digest(approved.head),
            tail_sha256=digest(approved.tails[0]),
            **{
                key: head[key]
                for key in ("state", "fence", "revision", "tail_sequence", "inventory_sha256")
            },
        )
    )
    if fault.startswith("ack-"):
        ack[fault[4:] + "_sha256"] = "0" * 64
    confirmed = b"verified"
    refs = {}
    for idx, (domain, entry) in enumerate(contents["domains"].items()):
        refs[domain] = dict(
            enrollment_id=entry["enrollment_id"],
            authority_sha256=entry["enrollment_authority_sha256"],
            command_sha256=entry["enrollment_command_sha256"],
            receipt_sha256=ack["receipt_sha256"],
            head_sha256=ack["head_sha256"],
            fence=head["fence"],
            tail_sequence=head["tail_sequence"],
            tail_sha256=ack["tail_sha256"],
            source_sha256=source.source_sha256 if domain == "application_db" else str(idx) * 64,
            inventory_sha256=head["inventory_sha256"],
            **{
                key: entry[key]
                for key in ("database_origin_sha256", "schema_origin_sha256", "binding_sha256")
            },
        )
    if fault == "readback-source":
        refs["application_db"]["source_sha256"] = "c" * 64
    readbacks = {key: digest(encode(ref)) for key, ref in refs.items()}
    if fault == "readback-swap":
        readbacks["memory_db"], readbacks["knowledge_db"] = (
            readbacks["knowledge_db"],
            readbacks["memory_db"],
        )
    if fault == "readback-hash":
        readbacks["memory_db"] = "0" * 64
    activation = custody.make(
        "activation",
        digest(retained),
        reservation_sha256="1" * 64,
        assembly_head_sha256=digest(b"other" if fault == "activation" else confirmed),
        readbacks=readbacks,
    )
    assembly = SimpleNamespace(
        confirmed=b"changed" if fault == "confirmed" else confirmed,
        intent_digest="a" * 64,
        domain_authorities={"application_db": original},
        intent={"domains": {"application_db": {"command": cmd.record}}},
    )
    joint = SimpleNamespace(
        assembly=assembly,
        raw=retained,
        domains={"application_db": object() if fault == "owner" else original._owner},
    )
    owner = SimpleNamespace(_lineage=SimpleNamespace(payload_raw=b'{"binding":{}}'))
    lease = SimpleNamespace(
        prepared=SimpleNamespace(state=SimpleNamespace(joint=joint, owner=owner)),
        gate=gate,
        verified=SimpleNamespace(
            confirmed=confirmed,
            application_ack=encode(ack),
            accounting=encode(
                dict(
                    assembly_intent_sha256="a" * 64,
                    assembly_receipt_sha256=digest(confirmed),
                    domains=refs,
                )
            ),
        ),
        snapshot=SimpleNamespace(entries=(("activation", activation),)),
    )
    statements = []

    def execute(query, params=None):
        assert query.startswith("SELECT ")
        statements.append(query)
        if "domain_enrollment_head" in query:
            values = list(storage._capacity(stored.head))
            if fault == "aggregate":
                values[2] += 1
            rows = [] if fault == "head" else [(stored.head, *values)]
        elif "domain_enrollment_operations" in query:
            rows = [
                (
                    "enroll",
                    "foreign" if fault == "key" else cmd.record["operation_id"],
                    stored.operations[0],
                )
            ]
            if fault == "operations":
                rows *= 2
        else:
            assert "domain_enrollment_tail" in query and params == (4097,)
            rows = [(2 if fault == "sequence" else 1, stored.tails[0])]
            if fault == "extra":
                rows *= 2
            elif fault == "tail":
                rows = []
        return SimpleNamespace(fetchall=lambda: rows)

    db = SimpleNamespace(execute=execute)

    def check(active):
        assert active is lease
        if fault == "lost" and len(statements) == 2:
            raise ValueError("lost")
        return db

    def verify(conn, binding):
        assert conn is db and binding == {}
        if fault == "catalog":
            raise ValueError("catalog")

    monkeypatch.setattr(c10_tail_schema, "verify_forward_catalog", verify)
    monkeypatch.setattr(inputs, "validate_payload", lambda v: v)
    monkeypatch.setattr(absence, "_assert_current", check)
    monkeypatch.setattr(absence, "_capture_publisher", lambda active: source)
    if fault == "ok":
        assert absence._verify_genesis(lease) is None
        assert len(checks) == 2 and len(statements) == 3
    else:
        with pytest.raises(ValueError):
            absence._verify_genesis(lease)
        if fault == "catalog":
            assert not statements


def test_publisher_scans_fixed_set_only_after_registry_and_under_guard(monkeypatch):
    from types import SimpleNamespace

    from ai_support.deployment_control import allocation_publisher_source as publisher

    lease, db = object(), SimpleNamespace()
    events = []

    def verify(active):
        assert active is lease
        events.append("lease")
        return db

    def aggregate(conn, table):
        assert conn is db and events[-1] == "lease"
        events.append(table.name)
        return 0, 0, True

    def scan(conn, table, count, total, check):
        assert conn is db and count == total == 0
        assert set(census._NAMES) <= set(events)
        check()
        return {"name": table.name, "rows": []}

    with pytest.raises(ValueError):
        census._capture_publisher(lease)
    monkeypatch.setattr(publisher, "_assert_current", verify)
    monkeypatch.setattr(publisher, "_verify_lease", verify)
    monkeypatch.setattr(census, "_aggregate", aggregate)
    monkeypatch.setattr(census, "_scan", scan)
    assert census._capture_publisher(lease).row_counts == tuple((k, 0) for k in census._NAMES)
