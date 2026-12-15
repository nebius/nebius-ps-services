"""Independent transition, replay and refusal oracles for inert grant planning."""

import itertools
import json
from copy import deepcopy
from dataclasses import FrozenInstanceError, fields
from hashlib import sha256

import pytest

from ai_support.knowledge.corpus_grant_transitions import CorpusGrantError, plan_corpus_grant

K = dict(
    tenant_id="tenant",
    application_project_id="project",
    source_profile_id="source",
    corpus_id="corpus",
)


def wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(content):
    return sha256(content).hexdigest()


def command(current=None, *, operation="op1", action="replace", members=("user",)):
    return dict(
        schema_version=1,
        **K,
        operation_id=operation,
        expected_revision=json.loads(current)["revision"] if current else 0,
        expected_revision_sha256=digest(current) if current else None,
        action=action,
        importer_principal_ids=list(members),
        reader_principal_ids=list(members),
    )


def metadata(cmd, seq=1):
    return dict(
        schema_version=1,
        **K,
        operation_id=cmd["operation_id"],
        command_sha256=digest(wire(cmd)),
        recorded_seq=seq,
        recorded_at="2026-01-02T00:00:00.000000Z",
        installation_recovery_generation="installation-1",
        source_binding=dict(
            scope_sha256="1" * 64,
            publication_id="pub1",
            configuration_generation=1,
            import_sha256="2" * 64,
            application_recovery_generation="application-1",
        ),
        author_reference=dict(
            actor_user_id="human",
            human_lease_id="3" * 32,
            human_lease_sha256="4" * 64,
            identity_provider_id="idp",
            provider_revision=0,
            principal_authorization_revision=0,
            tenant_authorization_revision=0,
            project_authorization_revision=0,
            application_recovery_generation="application-1",
            admission_id="admission1",
            admission_sha256="5" * 64,
            authorized_at="2026-01-01T00:00:00.000000Z",
            expires_at="2027-01-01T00:00:00.000000Z",
        ),
    )


def arguments(cmd=None, *, current=None, retained=None, meta=None):
    cmd = command() if cmd is None else cmd
    return dict(
        command_bytes=wire(cmd),
        producer_metadata_bytes=wire(metadata(cmd) if meta is None else meta),
        current_head_bytes=current.new_head_bytes if current else None,
        current_revision_bytes=current.new_revision_bytes if current else None,
        retained_operation_revision_bytes=retained.new_revision_bytes if retained else None,
        retained_operation_receipt_bytes=retained.receipt_bytes if retained else None,
    )


def refusal(args, suffix):
    with pytest.raises(CorpusGrantError) as caught:
        plan_corpus_grant(**args)
    code = "corpus_grant_" + suffix
    assert caught.value.code == code
    assert caught.value.args == (code,)
    assert caught.value.__suppress_context__


def alter(args, slot, **changes):
    value = json.loads(args[slot])
    value.update(changes)
    args[slot] = wire(value)


def rejoin(args, *, retained=False, **changes):
    revision_slot = "retained_operation_revision_bytes" if retained else "current_revision_bytes"
    summary_slot = "retained_operation_receipt_bytes" if retained else "current_head_bytes"
    revision = json.loads(args[revision_slot])
    revision.update(changes)
    args[revision_slot] = wire(revision)
    summary = json.loads(args[summary_slot])
    summary.update({key: value for key, value in changes.items() if key in summary})
    summary["revision_sha256"] = digest(args[revision_slot])
    args[summary_slot] = wire(summary)


def history():
    first_command = command()
    first = plan_corpus_grant(**arguments(first_command))
    deny = command(first.new_revision_bytes, operation="op2", action="deny", members=())
    second = plan_corpus_grant(**arguments(deny, current=first, meta=metadata(deny, 2)))
    enable = command(second.new_revision_bytes, operation="op3", members=("reader",))
    third = plan_corpus_grant(**arguments(enable, current=second, meta=metadata(enable, 3)))
    return first_command, first, second, third


def test_creation_exact_independent_bytes_and_immutable_redacted_plan():
    cmd = command()
    meta = metadata(cmd)
    result = plan_corpus_grant(**arguments(cmd, meta=meta))
    expected_revision = {
        **meta,
        "revision": 1,
        "predecessor_sha256": None,
        "importer_principal_ids": ["user"],
        "reader_principal_ids": ["user"],
        "state": "enabled",
        "scope_denial_epoch": 1,
    }
    assert result.new_revision_bytes == wire(expected_revision)
    expected_summary = dict(
        schema_version=1,
        **K,
        revision=1,
        revision_sha256=digest(wire(expected_revision)),
        scope_denial_epoch=1,
        recorded_seq=1,
        installation_recovery_generation="installation-1",
    )
    assert result.new_head_bytes == wire({**expected_summary, "state": "enabled"})
    assert result.receipt_bytes == wire(
        {
            **expected_summary,
            "operation_id": "op1",
            "command_sha256": digest(wire(cmd)),
            "qualified_for_runtime": False,
        }
    )
    assert result.replay is False and result.qualified_for_runtime is False
    assert [field.name for field in fields(result)] == [
        "receipt_bytes",
        "replay",
        "new_revision_bytes",
        "new_head_bytes",
        "qualified_for_runtime",
    ]
    assert not hasattr(result, "__dict__")
    assert repr(result) == "CorpusGrantPlan(<redacted>)"
    with pytest.raises(FrozenInstanceError):
        result.replay = True


def test_replace_deny_reenable_and_empty_replacement():
    _, first, second, third = history()
    for index, result in enumerate((first, second, third), 1):
        revision = json.loads(result.new_revision_bytes)
        assert (
            revision["revision"]
            == revision["scope_denial_epoch"]
            == revision["recorded_seq"]
            == index
        )
        assert revision["state"] == ("denied" if index == 2 else "enabled")
    empty = command(third.new_revision_bytes, operation="op4", members=())
    result = plan_corpus_grant(**arguments(empty, current=third, meta=metadata(empty, 4)))
    assert json.loads(result.new_revision_bytes)["state"] == "enabled"
    assert json.loads(result.new_revision_bytes)["reader_principal_ids"] == []


@pytest.mark.parametrize("presence", list(itertools.product((False, True), repeat=4)))
def test_all_nullable_pair_combinations(presence):
    _, first, _, _ = history()
    args = arguments(current=first, retained=first)
    names = (
        "current_head_bytes",
        "current_revision_bytes",
        "retained_operation_revision_bytes",
        "retained_operation_receipt_bytes",
    )
    for key, present in zip(names, presence, strict=True):
        if not present:
            args[key] = None
    if presence[0] != presence[1] or presence[2] != presence[3]:
        refusal(args, "incomplete_pair")
    elif presence[2] and not presence[0]:
        refusal(args, "stored_state_mismatch")
    elif presence[0] and not presence[2]:
        refusal(args, "cas_conflict")
    else:
        assert plan_corpus_grant(**args).replay == presence[2]


def test_envelopes_precede_parsing_and_parse_precedes_pair_checks():
    args = arguments()
    args["command_bytes"] = b"not json"
    args["retained_operation_receipt_bytes"] = b"x" * 65537
    refusal(args, "record_too_large")
    args["retained_operation_receipt_bytes"] = b"{}"
    refusal(args, "invalid_record")
    args = arguments()
    args["current_head_bytes"] = b"{}"
    refusal(args, "invalid_record")


@pytest.mark.parametrize(
    "slot",
    [
        "producer_metadata_bytes",
        "current_head_bytes",
        "current_revision_bytes",
        "retained_operation_revision_bytes",
        "retained_operation_receipt_bytes",
    ],
)
@pytest.mark.parametrize("key", list(K))
def test_every_scope_substitution(slot, key):
    _, first, _, _ = history()
    args = arguments(current=first, retained=first)
    alter(args, slot, **{key: "different"})
    refusal(args, "scope_mismatch")


@pytest.mark.parametrize(
    "slot",
    [
        "producer_metadata_bytes",
        "current_head_bytes",
        "current_revision_bytes",
        "retained_operation_revision_bytes",
        "retained_operation_receipt_bytes",
    ],
)
def test_every_installation_recovery_substitution(slot):
    _, first, _, _ = history()
    args = arguments(current=first, retained=first)
    alter(args, slot, installation_recovery_generation="other")
    refusal(args, "recovery_mismatch")


@pytest.mark.parametrize(
    "slot",
    ["producer_metadata_bytes", "current_revision_bytes", "retained_operation_revision_bytes"],
)
@pytest.mark.parametrize("part", ["source_binding", "author_reference"])
def test_every_application_recovery_substitution(slot, part):
    _, first, _, _ = history()
    args = arguments(current=first, retained=first)
    changed = json.loads(args[slot])[part]
    changed["application_recovery_generation"] = "other"
    alter(args, slot, **{part: changed})
    refusal(args, "recovery_mismatch")


@pytest.mark.parametrize("field,value", [("operation_id", "another"), ("command_sha256", "0" * 64)])
def test_metadata_command_correspondence(field, value):
    args = arguments()
    alter(args, "producer_metadata_bytes", **{field: value})
    refusal(args, "provenance_mismatch")


@pytest.mark.parametrize(
    "slot",
    ["producer_metadata_bytes", "current_revision_bytes", "retained_operation_revision_bytes"],
)
@pytest.mark.parametrize("instant", ["2025-12-31T23:59:59.999999Z", "2027-01-01T00:00:00.000000Z"])
def test_authorization_window_bounds(slot, instant):
    _, first, _, _ = history()
    args = arguments(current=first, retained=first)
    alter(args, slot, recorded_at=instant)
    refusal(args, "provenance_mismatch")


def test_authorization_window_inclusive_start():
    cmd = command()
    meta = metadata(cmd)
    meta["recorded_at"] = meta["author_reference"]["authorized_at"]
    assert plan_corpus_grant(**arguments(cmd, meta=meta)).replay is False


@pytest.mark.parametrize(
    "slot,field,value",
    [
        (slot, field, value)
        for slot, fields_to_change in (
            (
                "current_head_bytes",
                [
                    ("revision_sha256", "0" * 64),
                    ("revision", 2),
                    ("state", "denied"),
                    ("scope_denial_epoch", 2),
                    ("recorded_seq", 2),
                ],
            ),
            (
                "retained_operation_receipt_bytes",
                [
                    ("revision_sha256", "0" * 64),
                    ("revision", 2),
                    ("scope_denial_epoch", 2),
                    ("recorded_seq", 2),
                    ("operation_id", "other"),
                    ("command_sha256", "0" * 64),
                ],
            ),
        )
        for field, value in fields_to_change
    ],
)
def test_summary_joins_exact_originals(slot, field, value):
    _, first, _, _ = history()
    args = arguments(current=first, retained=first)
    alter(args, slot, **{field: value})
    refusal(args, "stored_state_mismatch")


@pytest.mark.parametrize("index", [1, 2, 3])
def test_exact_replay_after_denial_reenable_and_publication(index):
    cmd, first, second, third = history()
    meta = metadata(cmd, 1)  # Replay allocates no new sequence, even after later heads.
    meta["source_binding"].update(
        publication_id="pub2",
        scope_sha256="a" * 64,
        import_sha256="b" * 64,
        configuration_generation=9,
    )
    meta["author_reference"].update(
        human_lease_id="6" * 32,
        human_lease_sha256="7" * 64,
        admission_id="admission2",
        admission_sha256="8" * 64,
    )
    args = arguments(cmd, current=(first, second, third)[index - 1], retained=first, meta=meta)
    before = deepcopy(args)
    result = plan_corpus_grant(**args)
    assert result.receipt_bytes is args["retained_operation_receipt_bytes"]
    assert result.receipt_bytes == first.receipt_bytes
    assert result.replay is True and result.new_revision_bytes is result.new_head_bytes is None
    assert result.qualified_for_runtime is False and args == before


@pytest.mark.parametrize("field,value", [("operation_id", "other"), ("command_sha256", "0" * 64)])
def test_retained_operation_collision(field, value):
    _, first, _, third = history()
    args = arguments(current=third, retained=first)
    rejoin(args, retained=True, **{field: value})
    refusal(args, "operation_conflict")


@pytest.mark.parametrize(
    "changes",
    [
        {"importer_principal_ids": []},
        {"reader_principal_ids": []},
        {"state": "denied", "importer_principal_ids": [], "reader_principal_ids": []},
        {"revision": 2, "predecessor_sha256": "0" * 64},
    ],
)
def test_retained_operation_must_reproduce_command(changes):
    _, first, _, third = history()
    args = arguments(current=third, retained=first)
    # Use a larger current gap so adjacency is not the reason for refusal.
    rejoin(args, revision=5)
    rejoin(args, retained=True, **changes)
    refusal(args, "stored_state_mismatch")


def test_replay_predecessor_must_match_original_command_after_valid_joins():
    _, first, second, third = history()
    cmd = command(first.new_revision_bytes, operation="op2", action="deny", members=())
    args = arguments(cmd, current=third, retained=second, meta=metadata(cmd, 2))
    rejoin(args, retained=True, predecessor_sha256="0" * 64)
    rejoin(args, predecessor_sha256=digest(args["retained_operation_revision_bytes"]))
    refusal(args, "stored_state_mismatch")


def test_denial_can_be_the_initial_revision_and_is_replayable():
    cmd = command(action="deny", members=())
    result = plan_corpus_grant(**arguments(cmd))
    revision = json.loads(result.new_revision_bytes)
    assert revision["state"] == "denied" and revision["scope_denial_epoch"] == 1
    assert (
        plan_corpus_grant(**arguments(cmd, current=result, retained=result)).receipt_bytes
        == result.receipt_bytes
    )


def test_revision_and_epoch_increment_independently_to_maximum():
    _, first, _, _ = history()
    args = arguments(current=first)
    rejoin(args, revision=2**53 - 2, predecessor_sha256="0" * 64, scope_denial_epoch=23)
    cmd = command(args["current_revision_bytes"], operation="new")
    args.update(command_bytes=wire(cmd), producer_metadata_bytes=wire(metadata(cmd, 2)))
    result = plan_corpus_grant(**args)
    revision = json.loads(result.new_revision_bytes)
    assert revision["revision"] == 2**53 - 1
    assert revision["scope_denial_epoch"] == 24


def test_replay_actor_is_fixed_but_new_lease_is_allowed():
    cmd, first, _, third = history()
    meta = metadata(cmd)
    meta["author_reference"]["actor_user_id"] = "different"
    refusal(arguments(cmd, current=third, retained=first, meta=meta), "provenance_mismatch")


@pytest.mark.parametrize(
    "changes",
    [
        {"scope_denial_epoch": 1},
        {"recorded_seq": 1},
        {"recorded_at": "2026-01-01T00:00:00.000000Z"},
        {"predecessor_sha256": "0" * 64},
    ],
)
def test_adjacent_history_requires_order_and_predecessor(changes):
    _, first, second, _ = history()
    args = arguments(current=second, retained=first)
    rejoin(args, **changes)
    refusal(args, "stored_state_mismatch")


def test_equal_revision_requires_exact_bytes_and_future_retained_refuses():
    _, first, second, _ = history()
    args = arguments(current=first, retained=first)
    rejoin(args, retained=True, recorded_seq=2)
    refusal(args, "stored_state_mismatch")
    refusal(arguments(current=first, retained=second), "stored_state_mismatch")


def test_gapped_history_does_not_claim_complete_ancestry():
    _, first, _, third = history()
    args = arguments(current=third, retained=first)
    rejoin(args, predecessor_sha256="0" * 64)
    assert plan_corpus_grant(**args).replay is True


@pytest.mark.parametrize("case", ["missing_current", "unexpected_current", "revision", "digest"])
def test_new_command_cas(case):
    _, first, _, _ = history()
    cmd = command(first.new_revision_bytes, operation="new")
    current = first
    if case == "missing_current":
        current = None
    elif case == "unexpected_current":
        cmd = command()
    elif case == "revision":
        cmd["expected_revision"] += 1
    else:
        cmd["expected_revision_sha256"] = "0" * 64
    refusal(arguments(cmd, current=current, meta=metadata(cmd, 2)), "cas_conflict")


@pytest.mark.parametrize("counter", ["revision", "scope_denial_epoch"])
def test_overflow_precedes_sequence_refusal(counter):
    _, first, _, _ = history()
    args = arguments(current=first)
    changes = {counter: 2**53 - 1}
    if counter == "revision":
        changes["predecessor_sha256"] = "0" * 64
    rejoin(args, **changes)
    cmd = command(args["current_revision_bytes"], operation="new")
    args.update(command_bytes=wire(cmd), producer_metadata_bytes=wire(metadata(cmd, 1)))
    refusal(args, "counter_overflow")


def test_sequence_and_time_regression_and_order():
    _, first, _, _ = history()
    cmd = command(first.new_revision_bytes, operation="new")
    meta = metadata(cmd, 1)
    meta["recorded_at"] = "2026-01-01T00:00:00.000000Z"
    refusal(arguments(cmd, current=first, meta=meta), "sequence_conflict")
    meta["recorded_seq"] = 2
    refusal(arguments(cmd, current=first, meta=meta), "provenance_mismatch")
    meta["recorded_at"] = "2026-01-02T00:00:00.000000Z"
    assert plan_corpus_grant(**arguments(cmd, current=first, meta=meta)).replay is False


def test_scope_precedes_recovery_and_recovery_precedes_stored_join():
    _, first, _, _ = history()
    args = arguments(current=first, retained=first)
    alter(
        args,
        "current_head_bytes",
        tenant_id="wrong",
        installation_recovery_generation="wrong",
        revision_sha256="0" * 64,
    )
    refusal(args, "scope_mismatch")
    alter(args, "current_head_bytes", tenant_id=K["tenant_id"])
    refusal(args, "recovery_mismatch")


def test_generated_record_limit_returns_nothing():
    # Each input fits; their closed union does not. Memberships retain sorted unique Text.
    members = tuple(f"{i:02}" + "x" * 470 for i in range(64))
    cmd = command(members=members)
    meta = metadata(cmd)
    for key in K:
        cmd[key] = meta[key] = "s" * 512
    meta["command_sha256"] = digest(wire(cmd))
    meta["installation_recovery_generation"] = "i" * 512
    for part, keys in (
        ("source_binding", ["application_recovery_generation"]),
        (
            "author_reference",
            ["actor_user_id", "identity_provider_id", "application_recovery_generation"],
        ),
    ):
        for key in keys:
            meta[part][key] = "a" * 512
    assert len(wire(cmd)) <= 65536 and len(wire(meta)) <= 65536
    refusal(arguments(cmd, meta=meta), "record_too_large")


def test_planning_has_no_io_clock_entropy_or_global_schema(monkeypatch):
    import builtins
    import os
    import socket
    import time
    from pathlib import Path

    from ai_support.contracts import ContractRegistry

    args = arguments()

    def forbidden(*_args, **_kwargs):
        raise AssertionError("forbidden effect")

    for owner, name in (
        (builtins, "open"),
        (Path, "read_bytes"),
        (Path, "read_text"),
        (Path, "write_bytes"),
        (socket, "socket"),
        (time, "time"),
        (time, "monotonic"),
        (os, "urandom"),
        (ContractRegistry, "__init__"),
    ):
        monkeypatch.setattr(owner, name, forbidden)
    result = plan_corpus_grant(**args)
    args.update(
        current_head_bytes=result.new_head_bytes,
        current_revision_bytes=result.new_revision_bytes,
        retained_operation_revision_bytes=result.new_revision_bytes,
        retained_operation_receipt_bytes=result.receipt_bytes,
    )
    assert plan_corpus_grant(**args).replay is True
