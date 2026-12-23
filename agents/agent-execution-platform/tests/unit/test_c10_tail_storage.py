"""Detached data checks and original-authority refusals; no synthetic custody credit."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from tests.unit.test_c10_tail_records import binding, identity
from tests.unit.test_c10_tail_transitions import History

from ai_support.domain_budgets import c10_tail_storage as storage
from ai_support.domain_budgets.c10_tail_records import C10Tail
from ai_support.domain_budgets.enrollment_records import EnrollmentError, encode


def test_current_projection_reaches_original_installation_authority(monkeypatch):
    from tests.fixtures.installation_schema import synthetic_projection

    from ai_support.db import installation_schema

    connection, binding = object(), {"owner_role": "owner", "runtime_role": "runtime"}

    def refuse_original(actual, selected):
        assert actual is connection and selected is binding
        raise RuntimeError("declared original authority refusal")

    monkeypatch.setattr(installation_schema, "_application_authority", refuse_original)
    with pytest.raises(RuntimeError, match="declared original authority refusal"):
        storage.verify_current_schema(connection, binding, synthetic_projection({}))


def test_schema_refusal_precedes_any_tail_read(monkeypatch):
    from ai_support.contracts import canonical_json

    events = []
    connection = SimpleNamespace(execute=lambda *_: pytest.fail("read after schema refusal"))
    owner = SimpleNamespace(_opened_connection=connection)
    lease = SimpleNamespace(payload=canonical_json({"binding": {}, "schema": {}}))
    monkeypatch.setattr(storage, "_assert_current", lambda *_: events.append("lease"))

    def refuse(actual, binding, projection):
        assert actual is connection and binding == projection == {}
        events.append("schema")
        raise ValueError("declared stale originals")

    monkeypatch.setattr(storage, "verify_current_schema", refuse)
    with pytest.raises(ValueError, match="declared stale originals"):
        storage._read(owner, lease, object())
    assert events == ["lease", "schema"]


@pytest.mark.parametrize("entry", (storage._read_current, storage._persist_current))
@pytest.mark.parametrize("owner", (None, object(), SimpleNamespace()))
def test_supplied_owner_and_plan_never_confer_custody(entry, owner):
    arguments = (owner, object())
    if entry is storage._persist_current:
        arguments += (History().plan, object())
    with pytest.raises(EnrollmentError, match="owner_unavailable"):
        entry(*arguments)


def test_tail_reserve_bytes_are_in_existing_aggregate_projection():
    h = History([binding()])
    rows = storage._capacity(h.plan.head)
    reserves = h.head["reserves"]
    assert rows[:4] == (10, 1000, 4, 81920)
    assert rows[4] == sum(v for k, v in reserves.items() if k.endswith("rows"))
    assert (
        rows[5]
        == sum(v for k, v in reserves.items() if k.endswith("bytes"))
        + reserves["c10_tail_rows"] * 16384
    )


def test_full_mixed_prefix_reconstruction_and_lost_reply_after_close():
    from tests.unit.test_source_tail_records import admission
    from tests.unit.test_source_tail_transitions import plan_request, refusal, source_step

    h = History()
    retained = [h.plan]
    request = admission()
    retained.append(source_step(h, request))
    reserve = h.head["reserves"]
    assert (
        storage._capacity(h.plan.head)[5]
        == sum(v for k, v in reserve.items() if k.endswith("bytes"))
        + (reserve["c10_tail_rows"] + reserve["source_tail_rows"]) * 16384
    )
    planned = plan_request(request)
    retained.append(source_step(h, planned))
    retained.append(h.close())
    retained.append(source_step(h, refusal(planned, growth=-2)))
    stored = storage._StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails))
    for plan in retained:
        assert storage._retained(plan, stored)
        sequence = C10Tail(plan.appended_tails[-1]).record["sequence"]
        operations = tuple(
            raw
            for raw in h.operations
            if storage.C10Operation(raw).record["receipt"]["sequence"] <= sequence
        )
        assert storage._prefix_head(h.authority, operations, tuple(h.tails[:sequence])) == plan.head


@pytest.mark.parametrize("physical_bytes", [999, 1000, 1001])
def test_physical_shrink_does_not_rewrite_cumulative_charges(monkeypatch, physical_bytes):
    h = History()
    monkeypatch.setattr(
        storage,
        "_capture_current",
        lambda *_: SimpleNamespace(
            source_sha256=h.head["source_sha256"],
            row_counts=(("actual", 10),),
            source_bytes=physical_bytes,
        ),
    )
    monkeypatch.setattr(storage, "_grants", lambda *_: {})
    if physical_bytes > 1000:
        with pytest.raises(ValueError, match="source_originals"):
            storage._source_current(None, None, None, h.plan.head, h.tails)
    else:
        storage._source_current(None, None, None, h.plan.head, h.tails)


def test_exact_lost_reply_replay_survives_later_terminal_history():
    h = History([binding()])
    enroll = h.plan
    h.transition("hold")
    hold = h.plan
    h.transition("claim")
    h.close()
    h.transition("complete")
    stored = storage._StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails))
    assert storage._retained(enroll, stored)
    assert storage._retained(hold, stored)
    assert stored.head == h.plan.head


@pytest.mark.parametrize("field", ("head", "operation_or_none", "appended_tails", "receipt"))
def test_changed_original_plan_is_not_exact_replay(field):
    h = History([binding()])
    stored = storage._StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails))
    replacements = {
        "head": h.plan.head + b" ",
        "operation_or_none": h.plan.operation_or_none + b" ",
        "appended_tails": (h.tails[-1],),
        "receipt": h.plan.receipt + b" ",
    }
    with pytest.raises((ValueError, TypeError)):
        storage._retained(replace(h.plan, **{field: replacements[field]}), stored)


def test_foreign_receipt_never_matches_same_sequence():
    h, foreign = History(), History([binding(identity("foreign"))])
    stored = storage._StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails))
    assert not storage._retained(foreign.plan, stored)


@pytest.mark.parametrize("change", ("head_cas", "missing_operation", "boolean_sequence"))
def test_retained_effect_does_not_make_changed_expected_plan_an_exact_replay(change):
    h = History([binding()])
    if change != "missing_operation":
        h.transition("hold")
    plan = h.plan
    if change == "head_cas":
        plan = replace(plan, expected_head_sha256="0" * 64)
    elif change == "missing_operation":
        plan = replace(plan, operation_or_none=None)
    else:
        plan = replace(plan, expected_tail_sequence=True)
    with pytest.raises(ValueError):
        storage._retained(
            plan, storage._StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails))
        )


@pytest.mark.parametrize("sequence", (2, 4096))
def test_replay_prefix_refusal_has_bounded_input_error(sequence):
    h = History([binding()])
    tail = C10Tail(h.tails[-1]).record
    tail["sequence"] = sequence
    plan = replace(
        h.plan,
        appended_tails=(encode(tail),),
        expected_tail_sequence=sequence - 1,
        expected_tail_sha256=C10Tail(h.tails[0]).digest,
        expected_head_sha256="0" * 64,
    )
    with pytest.raises(ValueError):
        storage._retained(
            plan, storage._StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails))
        )


@pytest.mark.parametrize("mutation", ("cas", "tail", "receipt", "float"))
def test_bad_plan_refuses_before_any_sql_write(monkeypatch, mutation):
    h = History([binding()])
    stored = storage._StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails))
    purpose = SimpleNamespace(record=h.authority, recheck=lambda: None)
    monkeypatch.setattr(storage, "_authority", lambda *_: purpose)
    monkeypatch.setattr(storage, "_read", lambda *_: stored)
    monkeypatch.setattr(
        storage, "_source_current", lambda *_: pytest.fail("invalid plan reached originals")
    )
    h.transition("hold")
    plan = h.plan
    if mutation == "cas":
        plan = replace(plan, expected_head_sha256="0" * 64)
    elif mutation == "tail":
        tail = C10Tail(plan.appended_tails[0]).record
        tail["body"]["previous_grant_tail_sha256"] = "0" * 64
        plan = replace(plan, appended_tails=(encode(tail),))
    elif mutation == "receipt":
        plan = replace(plan, receipt=stored.operations[0])
    elif mutation == "float":
        plan = replace(plan, head=plan.head.replace(b'"source_rows":10,', b'"source_rows":10.0,'))
    from ai_support.deployment_control import c10_source_delta

    monkeypatch.setattr(c10_source_delta, "_assert_change", lambda *_: None)
    change = SimpleNamespace(persisted=None, stored=stored)
    with pytest.raises(ValueError):
        storage._persist_current(object(), object(), plan, change)


def qualification_join_fixture():
    """Validated detached Q and original rows; no database or authority credit."""
    from tests.unit.test_model_qualification import qualification_record

    from ai_support.contracts import canonical_json, strict_json
    from ai_support.domain_budgets.enrollment_records import digest
    from ai_support.model_configurations.qualification import _time, decode_model_qualification

    q = strict_json(canonical_json(qualification_record()).replace(b"2030-", b"2020-"))
    blobs = {
        key: ("retained-" + key).encode()
        for key in ("request", "response", "transcript", "observation")
    }
    q["grant_sha256"] = digest(canonical_json(q["grant"]))
    q["reservation"]["grant_sha256"] = q["grant_sha256"]
    q["executor_transcript_sha256"] = digest(blobs["transcript"])
    q["independent_observations_sha256"] = digest(blobs["observation"])
    q["completion"].update(
        grant_sha256=q["grant_sha256"], transcript_sha256=q["executor_transcript_sha256"]
    )
    q["completion"]["receipt_sha256"] = digest(
        canonical_json({k: v for k, v in q["completion"].items() if k != "receipt_sha256"})
    )
    q["qualification_id"] = "pmq:" + digest(
        canonical_json(
            dict(
                profile=q["qualification_profile"],
                operation_id=q["operation_id"],
                completion_receipt_sha256=q["completion"]["receipt_sha256"],
            )
        )
    )
    retained = decode_model_qualification(canonical_json(q))
    context = {
        key: q[key]
        for key in ("project_revision", "connection_revision", "authority", "admitted_at")
    }
    context["approval_document"] = {"declared": "historical"}
    row = dict(
        operation_context=canonical_json(context),
        report=canonical_json(
            {key + "_sha256": digest(blobs[key]) for key in ("request", "response")}
        ),
        grant_record=canonical_json(dict(grant=q["grant"])),
        completion_record=canonical_json(q["completion"]),
    )
    row["operation_state"] = "succeeded"
    row["operation_record"] = canonical_json(dict(state="succeeded", blocking_codes=[]))
    report = strict_json(row["report"])
    report.update(status=q["status"], blocking_codes=q["blocking_codes"])
    row["report"] = canonical_json(report)
    p = q["project_revision"]
    binding_ = dict(
        tenant_id=p["tenant_id"],
        application_project_id=p["application_project_id"],
        configuration_id=p["configuration_id"],
        configuration_revision=p["revision"],
    )
    ident = {
        key: q[key] for key in ("deployment_id", "environment_id", "operation_id", "grant_sha256")
    }
    ident["reservation_id"] = q["reservation"]["reservation_id"]
    found = [
        p["configuration_id"],
        p["revision"],
        q["qualification_id"],
        q["deployment_id"],
        q["environment_id"],
        q["completion"]["receipt_sha256"],
        retained.canonical_bytes,
        retained.digest,
        canonical_json(context["approval_document"]),
        blobs["request"],
        blobs["response"],
        blobs["transcript"],
        blobs["observation"],
        _time(q["valid_until"]),
    ]
    return row, ident, binding_, found


@pytest.mark.parametrize("changed_column", [None, *range(14)])
def test_completed_original_q_join_accepts_retained_expired_bytes_and_rejects_tampering(
    changed_column,
):
    from datetime import timedelta

    row, ident, binding_, found = qualification_join_fixture()
    if changed_column is not None:
        original = found[changed_column]
        found[changed_column] = (
            original + 1
            if type(original) is int
            else original + b"x"
            if type(original) is bytes
            else original + "x"
            if type(original) is str
            else original + timedelta(seconds=1)
        )

    class Connection:
        def execute(self, query, params):
            assert "FROM aep.project_model_qualifications" in query
            assert params == (
                binding_["tenant_id"],
                binding_["application_project_id"],
                ident["operation_id"],
            )
            return SimpleNamespace(fetchone=lambda: tuple(found))

    if changed_column is None:
        storage._qualification_original(Connection(), row, ident, {"state": "completed"}, binding_)
    else:
        with pytest.raises(ValueError):
            storage._qualification_original(
                Connection(), row, ident, {"state": "completed"}, binding_
            )


@pytest.mark.parametrize(
    "fault", ["state", "record_state", "record_codes", "report_status", "report_codes"]
)
def test_completed_q_requires_matching_terminal_operation_and_report(fault):
    from ai_support.contracts import canonical_json, strict_json

    row, ident, binding_, found = qualification_join_fixture()
    if fault == "state":
        row["operation_state"] = "running"
    else:
        name = "operation_record" if fault.startswith("record_") else "report"
        record = strict_json(row[name])
        field = (
            "state"
            if fault == "record_state"
            else "status"
            if fault == "report_status"
            else "blocking_codes"
        )
        record[field] = ["qualification_unavailable"] if field == "blocking_codes" else "failed"
        row[name] = canonical_json(record)
    connection = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: tuple(found)))
    with pytest.raises(ValueError, match="qualification_originals"):
        storage._qualification_original(connection, row, ident, {"state": "completed"}, binding_)
