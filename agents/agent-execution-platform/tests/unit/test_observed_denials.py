"""Original-observer composition; in-memory custody is not genuine origin proof."""

import asyncio
import copy
import threading
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from time import monotonic
from types import MethodType, SimpleNamespace

import pytest
from tests.unit.test_local_journal import inputs as inputs
from tests.unit.test_sealed_source import sealed_component

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.journal_owner import _FiniteJournalOwner
from ai_support.local_operators import runtime_journal as runtime
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError, require
from ai_support.local_operators.journal import digest, full_scope


def model(inputs, count=3, mutate=None):
    def facts(entry):
        entry["record"]["replay_facts"][0]["counter"] = entry["sequence"]
        if mutate:
            mutate(entry)

    case = sealed_component(inputs, count, mutate=facts)
    case.owner.lineage.originals.journal.pin = canonical_json(case.owner.pin)
    return case


def run(case, **limits):
    return strict_json(
        asyncio.run(
            case.observer.derive_sealed_denials(
                **{"max_entries": 4096, "max_bytes": 65536, **limits}
            )
        )
    )


@pytest.mark.parametrize("count", [0, 1, 3, 16])
def test_same_exact_observed_cut_produces_closed_unapplied_envelope(inputs, count):
    case = model(inputs, count)
    size = sum(row["bytes"] for row in case.entries)
    limits = dict(max_entries=count, max_bytes=max(1, size))
    result = run(case, **limits)
    assert set(result) == {
        "format",
        "sealed_source",
        "denial_projection",
        "applied",
        "source_history_complete",
        "recovery_authorized",
    }
    assert result["format"] == "aep.local-journal-observed-denials.v1"
    assert (
        result["applied"]
        is result["source_history_complete"]
        is result["recovery_authorized"]
        is False
    )
    agreement, projection = result["sealed_source"], result["denial_projection"]
    assert agreement["mutation_seal"] == case.seal
    assert agreement["observed_head"]["head"] == case.frozen
    assert agreement["genesis_head"] == case.genesis
    assert agreement["sealed_source_matches_prefix"] is True
    assert projection["format"] == "aep.local-journal-denials.v1"
    assert projection["scope"] == full_scope(case.owner.scope)
    assert projection["initialization_pin_sha256"] == digest(
        case.owner.lineage.originals.journal.pin
    )
    assert projection["frozen_head"] == agreement["observed_head"]["object_version"]
    assert projection["sequence"] == agreement["verified_entries"] == count
    assert projection["event_sha256"] == case.seal["head_sha256"]
    assert projection["verified_entry_bytes"] == agreement["verified_entry_bytes"] == size
    assert projection["limits"] == agreement["limits"] == limits
    assert projection["bootstrap_associations"] == []
    if count:
        assert len(projection["enrollments"]) == len(projection["operators"]) == 1
        assert projection["enrollments"][0]["totp_counter_floor"] == count
    else:
        assert projection["enrollments"] == projection["operators"] == []
    expected = [(row["key"], row["version_id"]) for row in reversed(case.entries)]
    assert [
        row for row in case.calls if isinstance(row, tuple) and "/entries/" in row[0]
    ] == expected
    assert case.calls.count(("sealed-source", {})) == 2
    with pytest.raises(LocalOperatorError):
        run(case)


@pytest.mark.parametrize(
    "fault", ["source", "pending", "request", "version", "bytes", "contradiction", "pin"]
)
def test_no_result_for_invalid_provenance_or_reducer_inputs(inputs, fault):
    case = model(
        inputs,
        mutate=(lambda e: e["record"]["replay_facts"][0].update(counter=1))
        if fault == "contradiction"
        else None,
    )
    row = case.publications["publish-1"]
    if fault == "source":
        case.seal["head_sha256"] = "f" * 64
    elif fault == "pending":
        row.update(state="pending", receipt=None)
    elif fault == "request":
        row["request"]["entry"]["record"]["sequence"] = 7
    elif fault == "version":
        row["receipt"]["entry"]["version_id"] = "different-version"
    elif fault == "bytes":
        ref = case.entries[0]
        case.objects[ref["key"], ref["version_id"]] += b" "
    elif fault == "pin":
        case.owner.lineage.originals.journal.pin += b" "
    with pytest.raises(LocalOperatorError):
        run(case)


@pytest.mark.parametrize("fault", ["seal", "head", "custody", "quiescence"])
def test_final_checks_follow_complete_result_construction(inputs, monkeypatch, fault):
    case = model(inputs)
    actual = runtime._observed_denials
    built = []

    def construct(*args):
        raw = actual(*args)
        built.append(raw)
        if fault == "seal":
            case.seal["epoch"] += 1
        elif fault == "head":
            value = copy.deepcopy(case.frozen)
            value["revision"] += 1
            case.objects[case.head_key, "frozen"] = canonical_json(value)
        elif fault == "custody":

            async def stale():
                raise LocalOperatorError("Original drift")

            case.owner.fresh = stale
        else:
            case.owner.quiet = lambda: False
        return raw

    monkeypatch.setattr(runtime, "_observed_denials", construct)
    with pytest.raises(LocalOperatorError):
        run(case)
    assert len(built) == 1


@pytest.mark.parametrize("fault", ["cancel", "expiry"])
@pytest.mark.parametrize("phase", ["reduction", "serialization"])
def test_real_owner_worker_is_joined_before_refusal(inputs, monkeypatch, fault, phase):
    case = model(inputs)
    owner = case.owner
    owner.cancel, owner.stop, owner._workers = threading.Event(), threading.Event(), set()
    owner.active, owner.end = True, monotonic() + 30
    owner.expiry = datetime.now(UTC) + timedelta(seconds=30)
    owner.lineage.before_effect = lambda: None
    owner.local = MethodType(_FiniteJournalOwner.local, owner)

    async def threaded(function, *args):
        if fault == "expiry" and function is runtime._observed_denials:
            owner.end = monotonic() + 0.06
            owner.expiry = datetime.now(UTC) + timedelta(seconds=0.06)
        return await _FiniteJournalOwner.threaded(owner, function, *args)

    owner.threaded = threaded
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    attribute = "derive_denials" if phase == "reduction" else "canonical_json"
    actual = getattr(runtime, attribute)
    loop_thread = threading.get_ident()

    def blocked(*args, **kwargs):
        # Only the full result serialization, not unrelated canonical records.
        if (
            phase == "serialization"
            and args[0].get("format") != "aep.local-journal-observed-denials.v1"
        ):
            return actual(*args, **kwargs)
        assert threading.get_ident() != loop_thread
        entered.set()
        try:
            assert release.wait(5)
            return actual(*args, **kwargs)
        finally:
            finished.set()

    monkeypatch.setattr(runtime, attribute, blocked)

    async def exercise():
        task = asyncio.create_task(
            case.observer.derive_sealed_denials(max_entries=3, max_bytes=65536)
        )
        try:
            deadline = monotonic() + 5
            while not entered.is_set():
                assert not task.done() and monotonic() < deadline
                await asyncio.sleep(0.01)
            if fault == "cancel":
                task.cancel()
            await asyncio.sleep(0.1)
            assert (
                not task.done() and not finished.is_set() and owner._workers and owner.stop.is_set()
            )
            release.set()
            with pytest.raises(asyncio.CancelledError if fault == "cancel" else ValueError):
                await asyncio.wait_for(asyncio.shield(task), 5)
            assert finished.is_set() and not owner._workers
        finally:
            release.set()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "command",
    [
        {"max_entries": True, "max_bytes": 1},
        {"max_entries": 4097, "max_bytes": 1},
        {"max_entries": 0, "max_bytes": 0},
        {"max_entries": 0, "max_bytes": 1, "projection": {}},
    ],
)
def test_cli_checks_closed_bounds_before_credentials(tmp_path, monkeypatch, capsys, command):
    from ai_support.local_operators import original_inputs

    def forbidden(*_):
        raise AssertionError("Loaded credentials before validating command")

    monkeypatch.setattr(original_inputs, "load_journal_observation_inputs", forbidden)
    path = tmp_path / "command.json"
    path.write_bytes(canonical_json(command))
    path.chmod(0o600)
    assert (
        main(
            [
                "journal-derive-denials",
                "--installation-inputs-file",
                "/unused",
                "--command-file",
                str(path),
            ]
        )
        == 1
    )
    assert capsys.readouterr().out == ""


def test_cli_emits_prepared_large_bytes_without_json_roundtrip(monkeypatch, capsys):
    from ai_support.local_operators import __main__ as cli

    raw = canonical_json({"value": "界" * (6 * 1024 * 1024)})
    assert len(raw) > 16 * 1024 * 1024

    async def prepared(args):
        require(args.action == "journal-derive-denials")
        return raw

    def forbidden(*args, **kwargs):
        raise AssertionError("Prepared output was decoded or reserialized")

    monkeypatch.setattr(cli, "_journal_command", prepared)
    monkeypatch.setattr(cli, "strict_json", forbidden)
    monkeypatch.setattr(cli.json, "dumps", forbidden)
    assert (
        main(
            [
                "journal-derive-denials",
                "--installation-inputs-file",
                "/unused",
                "--command-file",
                "/unused",
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert captured.out.encode() == raw + b"\n" and not captured.err


def test_large_observed_projection_through_real_cli_dispatch(inputs, tmp_path, monkeypatch, capsys):
    from ai_support.deployment_control import runtime_journal as operation
    from ai_support.local_operators import __main__ as cli
    from ai_support.local_operators import original_inputs

    def facts(entry):
        n = entry["sequence"]
        entry["record"].update(operation="enrollment.prepare", resource_id=f"e{n}")
        entry["record"]["replay_facts"] = [
            {
                "kind": "bootstrap_consumed",
                "enrollment_id": f"e{n}",
                "operator_id": "\U0001f680" * 508 + f"{n:04d}",
                "bootstrap_id": f"b{n}",
                "secret_uid": f"u{n}",
            }
        ]

    case, closed = model(inputs, 4096, mutate=facts), []
    limits = {"max_entries": 4096, "max_bytes": sum(row["bytes"] for row in case.entries)}
    assert limits["max_bytes"] <= 16 * 1024 * 1024
    prepared = []

    @asynccontextmanager
    async def observation(**values):
        try:
            yield case.observer
        finally:
            closed.append(True)

    actual = case.observer.derive_sealed_denials

    async def derive(**kwargs):
        raw = await actual(**kwargs)
        prepared.append(raw)
        assert len(raw) > 16 * 1024 * 1024
        return raw

    case.observer.derive_sealed_denials = derive
    witness = SimpleNamespace(close=lambda: True)
    cancel = threading.Event()
    monkeypatch.setattr(operation, "original_journal_observation", observation)
    monkeypatch.setattr(
        original_inputs,
        "load_journal_observation_inputs",
        lambda path: {"witness": witness, "cancel_event": cancel},
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Prepared output was decoded or reserialized")

    monkeypatch.setattr(cli, "strict_json", forbidden)
    monkeypatch.setattr(cli.json, "dumps", forbidden)
    path = tmp_path / "command.json"
    path.write_bytes(canonical_json(limits))
    path.chmod(0o600)
    assert (
        main(
            [
                "journal-derive-denials",
                "--installation-inputs-file",
                "/unused",
                "--command-file",
                str(path),
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert closed == [True] and cancel.is_set() and len(prepared) == 1
    assert captured.out.encode() == prepared[0] + b"\n" and not captured.err
    result = strict_json(prepared[0], max_bytes=len(prepared[0]))
    assert len(result["denial_projection"]["enrollments"]) == 4096
