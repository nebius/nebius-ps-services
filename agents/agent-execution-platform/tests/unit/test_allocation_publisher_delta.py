"""Detached physical source and enrollment calculations. No funding authority."""

from dataclasses import replace

import pytest
from tests.fixtures.domain_enrollment import command as enrollment_command
from tests.unit.test_allocation_current_custody import authority as joint_record
from tests.unit.test_application_funding import allocation, command, purpose, sha, wire
from tests.unit.test_c10_tail_transitions import History

from ai_support.deployment_control import allocation_current_custody_records as custody
from ai_support.deployment_control import c10_source_footprint as physical
from ai_support.deployment_control.allocation_publisher_delta import _plan_allocation_delta
from ai_support.domain_budgets.c10_tail_records import C10Head, C10Tail
from ai_support.domain_budgets.c10_tail_storage import _StoredC10
from ai_support.domain_budgets.c10_tail_transitions import validate_history

_TABLE = "aep.budget_allocations"
_COLUMNS = next(t.columns for t in physical._TABLES if t.name == _TABLE)


def _scan(row=None, *, extra=False):
    tables = [dict(name=k, rows=[]) for k in physical._NAMES]
    if row is not None:
        tables[physical._NAMES.index(_TABLE)]["rows"].append(row)
    if extra:
        tables[-1]["rows"].append(dict(key=[{"value": "elsewhere"}], row_sha256="5" * 64, bytes=22))
    return physical._CurrentSourceFootprint(
        sha(wire(dict(format="aep.current-source-30.v1", tables=tables))),
        tuple((v["name"], len(v["rows"])) for v in tables),
        sum(a["bytes"] for v in tables for a in v["rows"]),
        tuple(
            (v["name"], tuple((wire(a["key"]), a["row_sha256"], a["bytes"]) for a in v["rows"]))
            for v in tables
        ),
    )


def _allocation_row(value, change=None):
    data = {k: value[k] for k in ("tenant_id", "window_id", "domain", "window_start", "window_end")}
    data.update(
        policy_digest=value["policy_sha256"],
        recovery_id=value["recovery_generation"],
        fence="1",
        closed=False,
        fence_receipt=None,
        allocation_original=wire(value),
        allocation_original_sha256=sha(wire(value)),
    )
    for k, v in value["limits"].items():
        data[k + "_limit"] = str(v)
        data[k + "_partitioned"] = "0"
    if change:
        prior = data[change]
        data[change] = (
            "0" * 64
            if change == "policy_digest"
            else True
            if change == "closed"
            else "2026-02-01T00:00:00.000000Z"
            if change.startswith("window_")
            else b"other"
            if isinstance(prior, bytes)
            else b"{}"
            if prior is None
            else "999"
        )
    # Build a row independently of the production cell and row helpers.
    cells = []
    size = 0
    for col in _COLUMNS:
        v = data[col.name]
        size += (
            0
            if v is None
            else len(v)
            if type(v) is bytes
            else len(v.encode())
            if type(v) is str
            else len(wire(v))
        )
        if type(v) is bytes:
            v = {("octets" if col.sql_type == "bytea" else "utf8_octets"): len(v), "sha256": sha(v)}
        cells.append(dict(sql_type=col.sql_type, is_null=v is None, value=v))
    key = cells[:1]
    return dict(
        key=key,
        bytes=size,
        row_sha256=sha(
            wire(
                dict(
                    format="aep.current-source-row.v1",
                    table=_TABLE,
                    key=key,
                    cells=[sha(wire(v)) for v in cells],
                )
            )
        ),
    )


def _inputs():
    before = _scan()
    h = History(source=dict(sha256=before.source_sha256, rows=0, bytes=0))
    auth = h.authority.record
    joint = custody.authority(joint_record())
    original = allocation()
    publishing = purpose(funding=False)
    funding = purpose()
    for field in ("identity", "window_id", "window_start", "window_end", "global_policy_sha256"):
        publishing[field] = funding[field] = joint[field] = auth[field]
        if field != "identity":
            original[field] = auth[field]
    for k in original["origin"]:
        original["origin"][k] = publishing[k] = funding[k] = auth[k]
    cmd = enrollment_command(h.authority)
    app = joint["domains"]["application_db"]
    app.update(
        {k: auth[k] for k in app if k in auth},
        enrollment_authority_sha256=h.authority.digest,
        enrollment_command_sha256=sha(cmd.canonical_bytes),
    )
    pub = command()
    pub["authority_sha256"] = joint["publisher_authority_sha256"] = original[
        "publisher_authority_sha256"
    ] = sha(wire(publishing))
    original.update(
        joint_custody_authority_sha256=sha(wire(joint)),
        publication_request_sha256=sha(wire(pub)),
        funding_authority_sha256=sha(wire(funding)),
    )
    return original, dict(
        authority=h.authority,
        command=cmd,
        stored=_StoredC10(h.plan.head, tuple(h.operations), tuple(h.tails)),
        raw_joint=wire(joint),
        raw_original=wire(original),
        raw_publish_command=wire(pub),
        raw_publisher_purpose=wire(publishing),
        raw_funding_purpose=wire(funding),
        before=before,
        after=_scan(_allocation_row(original)),
    )


def test_one_insert_exact_charge_and_history():
    record, args = _inputs()
    plan = _plan_allocation_delta(**args)
    assert not plan.replay and len(plan.appended_tails) == 1
    head = C10Head(plan.head).record
    assert head["source_rows"] == 1 and head["source_bytes"] == _allocation_row(record)["bytes"]
    assert head["source_sha256"] == args["after"].source_sha256
    body = C10Tail(plan.appended_tails[0]).record["body"]
    assert body["request"]["identity"]["allocation_original_sha256"] == sha(wire(record))
    assert body["request"]["changes"][0]["after"]["sha256"] == _allocation_row(record)["row_sha256"]
    stored = args["stored"]
    validate_history(
        authority=args["authority"],
        head=plan.head,
        operations=stored.operations,
        tails=stored.tails + plan.appended_tails,
    )
    with pytest.raises(ValueError):
        _plan_allocation_delta(
            **{
                **args,
                "stored": _StoredC10(
                    plan.head, stored.operations, stored.tails + plan.appended_tails
                ),
            }
        )


@pytest.mark.parametrize("column", [c.name for c in _COLUMNS])
def test_substituted_projection_with_consistent_hash(column):
    value, args = _inputs()
    args["after"] = _scan(_allocation_row(value, column))
    with pytest.raises(ValueError):
        _plan_allocation_delta(**args)


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "sibling",
        "source_sha256",
        "source_bytes",
        "row_counts",
        "rows",
        "raw_joint",
        "raw_original",
        "raw_publisher_purpose",
        "raw_publish_command",
        "raw_funding_purpose",
        "stale",
        "changed_joint",
        "empty_limits",
    ],
)
def test_does_not_infer_absence_or_approve_substituted_input(fault):
    value, args = _inputs()
    if fault == "sibling":
        args["after"] = _scan(_allocation_row(value), extra=True)
    elif fault == "missing":
        args["after"] = args["before"]
    elif fault == "stale":
        args["before"] = replace(args["before"], source_sha256="5" * 64)
    elif fault.startswith("raw_"):
        args[fault] += b" "
    elif fault in ("changed_joint", "empty_limits"):
        if fault == "changed_joint":
            value["joint_custody_authority_sha256"] = "5" * 64
        else:
            value["limits"] = dict.fromkeys(value["limits"], 0)
        args.update(raw_original=wire(value), after=_scan(_allocation_row(value)))
    else:
        args["after"] = replace(args["after"], **{fault: getattr(args["before"], fault)})
    with pytest.raises(ValueError):
        _plan_allocation_delta(**args)
