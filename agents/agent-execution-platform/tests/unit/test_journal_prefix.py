"""Whole-prefix traversal with real validators and a bounded in-memory store."""

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from tests.unit.test_local_journal import binding_for, entry_for, genesis_for, pin_for
from tests.unit.test_local_journal import inputs as inputs

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.runtime_journal import _JournalOwner
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.journal import ZERO, ObjectVersion, digest
from ai_support.local_operators.runtime_journal import LocalJournalObserver


def component(inputs, count=3, mutate=None):
    _, scope, _ = inputs
    binding = binding_for(inputs)
    head_key = binding.head_key(scope)
    objects, calls, entries = {}, [], []

    def put(key, version, value):
        raw = canonical_json(value)
        objects[key, version] = raw
        return asdict(ObjectVersion(key, version, digest(raw), len(raw)))

    genesis = genesis_for(scope, binding)
    genesis_ref = put(head_key, "genesis", genesis)
    previous, event_hash = None, ZERO
    for sequence in range(1, count + 1):
        entry = entry_for(scope)
        entry.update(sequence=sequence, previous_entry=previous, previous_sha256=event_hash)
        entry["record"]["sequence"] = sequence
        if mutate:
            mutate(entry)
        entry["event_sha256"] = digest(canonical_json([entry["previous_sha256"], entry["record"]]))
        previous = put(binding.entry_key(scope, sequence), "entry-" + str(sequence), entry)
        event_hash = entry["event_sha256"]
        entries.append(previous)
    frozen = {
        **genesis,
        "phase": "frozen",
        "freeze_id": "frozen-prefix",
        "revision": count + 2,
        "sequence": count,
        "entry": previous,
        "event_sha256": event_hash,
    }
    put(head_key, "frozen", frozen)
    owner = _JournalOwner.__new__(_JournalOwner)
    owner._purpose, owner._action_started = "observation", False
    owner.scope, owner.binding, owner.pin = scope, binding, pin_for(scope, binding)
    owner.lineage = SimpleNamespace(
        locator_raw=canonical_json({"genesis_head": genesis_ref}),
        originals=SimpleNamespace(journal=SimpleNamespace(genesis=canonical_json(genesis))),
    )
    owner.local = lambda: None
    owner.expires = lambda: datetime.now(UTC) + timedelta(seconds=30)
    owner.quiet = lambda: True

    async def threaded(function, *args):
        owner.local()
        return function(*args)

    async def fresh():
        calls.append("fresh")

    async def call(action):
        assert action == "pin"
        calls.append(action)

    def get(key, expires, *, version_id=None):
        calls.append((key, version_id))
        selected = version_id or "frozen"
        return SimpleNamespace(
            state="verified",
            local_quiescent=True,
            raw=objects[key, selected],
            version_id=selected,
            etag='"' + selected + '"',
        )

    owner.threaded, owner.fresh, owner.call = threaded, fresh, call
    owner.storage = SimpleNamespace(get=get)
    return SimpleNamespace(
        owner=owner,
        observer=LocalJournalObserver(owner),
        entries=entries,
        objects=objects,
        calls=calls,
        head_key=head_key,
        genesis=genesis_ref,
        frozen=frozen,
    )


def run(case, **limits):
    return strict_json(asyncio.run(case.observer.verify_frozen_prefix(**limits)))


@pytest.mark.parametrize("count", [0, 1, 3, 16])
def test_exact_bound_verifies_every_entry_once_and_original_genesis(inputs, count):
    case = component(inputs, count)
    size = sum(row["bytes"] for row in case.entries)
    result = run(case, max_entries=count, max_bytes=max(1, size))
    assert result["format"] == "aep.local-journal-frozen-prefix.v1"
    assert result["verified_entries"] == count and result["verified_entry_bytes"] == size
    assert result["observed_head"]["head"] == case.frozen
    assert result["genesis_head"] == case.genesis
    assert result["limits"] == {"max_entries": count, "max_bytes": max(1, size)}
    assert result["source_history_complete"] is False and result["recovery_authorized"] is False
    expected = [(row["key"], row["version_id"]) for row in reversed(case.entries)]
    assert [
        row for row in case.calls if isinstance(row, tuple) and "/entries/" in row[0]
    ] == expected
    assert case.calls.count((case.head_key, "genesis")) == 1
    assert case.calls.count((case.head_key, None)) == 2
    assert case.calls.count((case.head_key, "frozen")) == 2
    assert case.calls[0:2] == ["pin", "fresh"] and case.calls[-1] == "fresh"
    with pytest.raises(LocalOperatorError):
        run(case, max_entries=count, max_bytes=max(1, size))


@pytest.mark.parametrize("field", ["max_entries", "max_bytes"])
@pytest.mark.parametrize("value", [True, False, None, "3", 1.5, -1, 16 * 1024 * 1024 + 1])
def test_invalid_bounds_never_begin_or_dispatch(inputs, field, value):
    case = component(inputs)
    with pytest.raises(LocalOperatorError):
        run(case, **{**dict(max_entries=3, max_bytes=16384), field: value})
    assert not case.owner._action_started and case.calls == []


@pytest.mark.parametrize("kind", ["count", "bytes", "zero-bytes", "entry-ceiling"])
def test_limits_withhold_success_and_never_fetch_unadmitted_entry(inputs, kind):
    case = component(inputs)
    limits = dict(max_entries=3, max_bytes=sum(row["bytes"] for row in case.entries))
    if kind == "count":
        limits["max_entries"] = 2
    elif kind == "bytes":
        limits["max_bytes"] -= 1
    elif kind == "zero-bytes":
        limits["max_bytes"] = 0
    else:
        limits["max_entries"] = 4097
    with pytest.raises(LocalOperatorError):
        run(case, **limits)
    read = [row for row in case.calls if isinstance(row, tuple) and "/entries/" in row[0]]
    assert len(read) == (2 if kind == "bytes" else 0)


@pytest.mark.parametrize(
    "fault", ["scope", "sequence", "facts", "cycle", "skip", "root", "link-hash"]
)
def test_old_canonical_but_invalid_chain_is_rejected(inputs, fault):
    def mutate(entry):
        if entry["sequence"] != (2 if fault in {"cycle", "skip", "link-hash"} else 1):
            return
        if fault == "scope":
            entry["scope"]["environment_id"] = "foreign"
        elif fault == "sequence":
            entry["record"]["sequence"] = 7
        elif fault == "facts":
            entry["record"]["replay_facts"][0]["kind"] = "grant"
        elif fault in {"cycle", "skip"}:
            entry["previous_entry"]["key"] = entry["previous_entry"]["key"].rsplit("/", 1)[0] + "/2"
        elif fault == "root":
            entry["previous_sha256"] = "e" * 64
        else:
            entry["previous_sha256"] = "f" * 64

    case = component(inputs, mutate=mutate)
    with pytest.raises(LocalOperatorError):
        run(case, max_entries=3, max_bytes=16384)


@pytest.mark.parametrize("fault", ["missing", "bytes", "hash", "version", "genesis"])
def test_exact_version_and_original_genesis_cannot_be_substituted(inputs, fault):
    case = component(inputs)
    target = case.genesis if fault == "genesis" else case.entries[0]
    key = target["key"], target["version_id"]
    if fault == "missing":
        del case.objects[key]
    elif fault == "genesis":
        case.owner.lineage.originals.journal.genesis = b"different retained original"
    elif fault in {"bytes", "hash"}:
        raw = case.objects[key]
        case.objects[key] = raw + b" " if fault == "bytes" else b"x" + raw[1:]
    else:
        actual = case.owner.storage.get

        def changed(key, expires, *, version_id=None):
            result = actual(key, expires, version_id=version_id)
            if version_id == target["version_id"]:
                result.version_id = "unrequested-version"
            return result

        case.owner.storage.get = changed
    with pytest.raises((LocalOperatorError, KeyError)):
        run(case, max_entries=3, max_bytes=16384)


@pytest.mark.parametrize(
    "fault", ["version", "etag", "publishing", "fresh", "quiet", "cancel", "deadline"]
)
def test_no_success_after_final_head_or_owner_changes(inputs, fault):
    case = component(inputs)
    actual_get, current_reads = case.owner.storage.get, []

    def changed(key, expires, *, version_id=None):
        result = actual_get(key, expires, version_id=version_id)
        if key == case.head_key and version_id is None:
            current_reads.append(True)
        if len(current_reads) == 2 and key == case.head_key:
            if fault == "version":
                result.version_id = "new-version"
            elif fault == "etag":
                result.etag = '"new-etag"'
        if key == case.entries[0]["key"]:
            if fault == "cancel":
                raise asyncio.CancelledError
            if fault == "deadline":
                raise LocalOperatorError("Expired")
        return result

    case.owner.storage.get = changed
    if fault == "publishing":
        case.frozen.update(phase="publishing", freeze_id=None, revision=4)
        case.objects[case.head_key, "frozen"] = canonical_json(case.frozen)
    elif fault == "quiet":
        case.owner.quiet = lambda: False
    elif fault == "fresh":

        async def fresh():
            case.calls.append("fresh")
            if case.calls.count("fresh") == 2:
                raise LocalOperatorError("Custody changed")

        case.owner.fresh = fresh
    with pytest.raises((LocalOperatorError, KeyError, asyncio.CancelledError)):
        run(case, max_entries=3, max_bytes=16384)


@pytest.mark.parametrize("method", ["prefix_head", "prefix_genesis"])
def test_publication_purpose_cannot_use_prefix_reader(inputs, method):
    case = component(inputs)
    case.owner._purpose, case.owner._action_started = "publication", True
    with pytest.raises(LocalOperatorError):
        asyncio.run(getattr(case.owner, method)())
    assert not case.calls


def test_cli_invalid_bounds_refuse_before_credential_loading(tmp_path, monkeypatch, capsys):
    from ai_support.local_operators import original_inputs

    def forbidden(*_):
        raise AssertionError("Loaded credentials for invalid limits")

    monkeypatch.setattr(original_inputs, "load_journal_observation_inputs", forbidden)
    command = tmp_path / "command.json"
    command.write_bytes(canonical_json({"max_entries": True, "max_bytes": 100}))
    command.chmod(0o600)
    assert (
        main(
            [
                "journal-verify-prefix",
                "--installation-inputs-file",
                "/unused",
                "--command-file",
                str(command),
            ]
        )
        == 1
    )
    assert capsys.readouterr().out == ""
