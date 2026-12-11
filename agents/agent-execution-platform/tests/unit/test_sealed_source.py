"""Bounded facade joins and closed SQL protocol; originals are component models."""

import asyncio
import copy

import pytest
from tests.unit.test_installation_database_io import payload as payload
from tests.unit.test_journal_prefix import component
from tests.unit.test_local_journal import inputs as inputs

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.runtime_journal import _JournalOwner
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.journal_transactions import validate_action, validate_result
from ai_support.local_operators.mutation_seal import FORMAT


def sealed_component(inputs, count=3, mutate=None):
    case = component(inputs, count, mutate=mutate)
    case.seal = {
        "format": FORMAT,
        "original_installation": {"component_only": True},
        "completed_enrollment": False,
        "epoch": 0,
        "sequence": count,
        "head_sha256": case.frozen["event_sha256"],
    }
    case.publications = {}
    for reference in case.entries:
        entry = strict_json(case.objects[reference["key"], reference["version_id"]])
        case.publications["publish-" + str(entry["sequence"])] = {
            "kind": "publish",
            "state": "verified",
            "request": {"entry": entry},
            "receipt": {"entry": reference},
        }

    async def call(action, **data):
        case.calls.append((action, data))
        if action == "pin":
            return None
        if action == "sealed-source":
            return {"state": "sealed", "seal": copy.deepcopy(case.seal)}
        assert action == "observe"
        return case.publications[data["operation_id"]]

    case.owner.call = call
    return case


def run(case, **limits):
    return strict_json(
        asyncio.run(
            case.observer.verify_sealed_source(
                **{"max_entries": 4096, "max_bytes": 65536, **limits}
            )
        )
    )


@pytest.mark.parametrize("count", [0, 1, 3, 16])
def test_every_exact_entry_joins_verified_source_and_seal_without_recovery_claim(inputs, count):
    case = sealed_component(inputs, count)
    size = sum(row["bytes"] for row in case.entries)
    result = run(case, max_entries=count, max_bytes=max(1, size))
    assert result["format"] == "aep.local-journal-sealed-source.v1"
    assert result["mutation_seal"] == case.seal
    assert result["verified_entries"] == count and result["verified_entry_bytes"] == size
    assert result["sealed_source_matches_prefix"] is True
    assert result["source_history_complete"] is result["recovery_authorized"] is False
    assert case.calls.count(("sealed-source", {})) == 2
    assert [row[1]["operation_id"] for row in case.calls if row[0] == "observe"] == [
        "publish-" + str(n) for n in range(count, 0, -1)
    ]
    with pytest.raises(LocalOperatorError):
        run(case)


@pytest.mark.parametrize("fault", ["pending", "kind", "request", "same-bytes-other-version"])
def test_each_publication_must_match_exact_traversed_entry(inputs, fault):
    case = sealed_component(inputs)
    row = copy.deepcopy(case.publications["publish-1"])
    case.publications["publish-1"] = row
    if fault == "pending":
        row.update(state="pending", receipt=None)
    elif fault == "kind":
        row["kind"] = "freeze"
    elif fault == "request":
        row["request"]["entry"]["record"]["sequence"] = 7
    else:
        # Hash/bytes/key are equal; the exact immutable version must also agree.
        row["receipt"]["entry"]["version_id"] = "identical-content-other-version"
    with pytest.raises(LocalOperatorError):
        run(case)


@pytest.mark.parametrize("field,value", [("sequence", 2), ("head_sha256", "f" * 64)])
def test_frozen_head_must_equal_persisted_cut_before_entry_reads(inputs, field, value):
    case = sealed_component(inputs)
    case.seal[field] = value
    with pytest.raises(LocalOperatorError):
        run(case)
    assert not any(isinstance(row, tuple) and row[0] == "observe" for row in case.calls)


def test_changed_final_seal_withholds_success(inputs):
    case = sealed_component(inputs)
    actual = case.owner.call

    async def changed(action, **data):
        if action == "sealed-source" and ("sealed-source", {}) in case.calls:
            case.seal["epoch"] += 1
        return await actual(action, **data)

    case.owner.call = changed
    with pytest.raises(LocalOperatorError):
        run(case)


@pytest.mark.parametrize("fault", ["seal", "entry-limit", "bytes", "cancel", "original"])
def test_refusal_and_limits_never_return_partial_agreement(inputs, fault):
    case = sealed_component(inputs)
    actual = case.owner.call

    async def changed(action, **data):
        if action == "sealed-source" and fault == "seal":
            raise LocalOperatorError("Open source")
        if action == "observe" and data["operation_id"] == "publish-1":
            if fault == "cancel":
                raise asyncio.CancelledError
            if fault == "original":
                raise LocalOperatorError("Original drift")
        return await actual(action, **data)

    case.owner.call = changed
    limits = {"max_entries": 2} if fault == "entry-limit" else {}
    if fault == "bytes":
        limits["max_bytes"] = sum(row["bytes"] for row in case.entries) - 1
    with pytest.raises((LocalOperatorError, asyncio.CancelledError)):
        run(case, **limits)


def test_publication_purpose_cannot_dispatch_new_sql_action(inputs):
    case = sealed_component(inputs)
    case.owner._purpose, case.owner._action_started = "publication", True
    with pytest.raises(LocalOperatorError):
        asyncio.run(_JournalOwner.call(case.owner, "sealed-source"))
    assert case.calls == []


@pytest.mark.parametrize("data", [{"seal": {}}, {"sequence": 0}, {"complete": True}])
def test_sql_action_accepts_no_caller_cut_or_complete_flag(data):
    with pytest.raises(LocalOperatorError):
        validate_action("sealed-source", data)


@pytest.mark.parametrize("fault", ["open", "origin", "boolean", "overflow", "extra"])
def test_sql_reply_is_closed_sealed_and_bound_to_original(payload, fault):
    seal = {
        "format": FORMAT,
        "original_installation": payload["origin"],
        "completed_enrollment": False,
        "epoch": 0,
        "sequence": 0,
        "head_sha256": "0" * 64,
    }
    result = {"state": "sealed", "seal": seal}
    assert validate_result(payload, "sealed-source", {}, result) == result
    if fault == "open":
        result.update(state="open", seal=None)
    elif fault == "origin":
        seal["original_installation"] = {}
    elif fault == "boolean":
        seal["sequence"] = False
    elif fault == "overflow":
        seal["sequence"] = 4097
    else:
        result["complete"] = True
    with pytest.raises(LocalOperatorError):
        validate_result(payload, "sealed-source", {}, result)


def test_cli_invalid_limits_refuse_before_loading_credentials(tmp_path, monkeypatch, capsys):
    from ai_support.local_operators import original_inputs

    def forbidden(*_):
        raise AssertionError("Loaded credentials before validating bounds")

    monkeypatch.setattr(original_inputs, "load_journal_observation_inputs", forbidden)
    command = tmp_path / "command.json"
    command.write_bytes(canonical_json({"max_entries": True, "max_bytes": 10}))
    command.chmod(0o600)
    assert (
        main(
            [
                "journal-verify-sealed-source",
                "--installation-inputs-file",
                "/unused",
                "--command-file",
                str(command),
            ]
        )
        == 1
    )
    assert capsys.readouterr().out == ""
