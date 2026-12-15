"""Detached retained-fact controls; no successful signature or original custody."""

import base64
import copy
import importlib
import inspect

import pytest
from tests.fixtures.configuration_accounting import evidence_row, history
from tests.unit.test_configuration_accounting import Connection, capture

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_accounting as accounting
from ai_support.deployment_control import configuration_accounting_provenance as product
from ai_support.deployment_control import configuration_model_control as current_control
from ai_support.deployment_control import configuration_verification as current_verification
from ai_support.deployment_control.configuration_inputs import digest


@pytest.mark.parametrize("maximum", [1, 10000])
def test_v2_retained_ceiling_is_exact_but_not_current_allocation_authority(maximum):
    rows = history(
        ("issued", "held", "claimed", "unknown", "completed"),
        revoked=True,
        plan_version=2,
        max_model_calls=maximum,
    )
    before = copy.deepcopy(rows)
    observation = capture(rows)
    assert rows == before and not observation.qualified_for_runtime
    assert observation.record["complete_allocation_accounting"] is False
    for row in rows:
        expected = product._reconstruct_plan_v2(row["template"], row["operation_id"])
        assert canonical_json(expected) == row["plan_record"]
        assert expected["budget"]["max_model_calls"] == maximum
        assert strict_json(row["grant_record"])["grant"]["budget"]["max_model_calls"] == maximum


@pytest.mark.parametrize("part", ["plan", "grant"])
@pytest.mark.parametrize("maximum", [None, True, False, 1.5, 0, -1, 10001, "1", 8])
def test_rehashed_v2_ceiling_substitution_cannot_pass_retained_provenance(part, maximum):
    row = history(plan_version=2, max_model_calls=7)[0]
    field = "plan_record" if part == "plan" else "grant_record"
    record = strict_json(row[field])
    budget = record["budget"] if part == "plan" else record["grant"]["budget"]
    if maximum is None:
        del budget["max_model_calls"]
    else:
        budget["max_model_calls"] = maximum
    row[field] = canonical_json(record)
    if part == "plan":
        row["plan_sha256"] = row["request_sha256"] = digest(row[field])
    else:
        row["grant_sha256"] = digest(row[field])
    before = copy.deepcopy(row)
    with pytest.raises(ValueError):
        product._validate(Connection([row]), row, "deployment", lambda: None, {})
    assert row == before


@pytest.mark.parametrize("part", ["template", "plan"])
def test_v1_v2_format_mix_cannot_acquire_model_call_capacity(part):
    current = history(plan_version=2, max_model_calls=7)[0]
    historical = history()[0]
    if part == "plan":
        current["plan_record"] = historical["plan_record"]
        current["plan_sha256"] = current["request_sha256"] = digest(current["plan_record"])
    else:
        # Preserve every original/authentication join for the old template while
        # substituting the v2 plan and matching local pins only.
        historical["plan_record"] = current["plan_record"]
        historical["plan_sha256"] = historical["request_sha256"] = digest(current["plan_record"])
        current = historical
    with pytest.raises(ValueError):
        product._validate(Connection([current]), current, "deployment", lambda: None, {})


@pytest.mark.parametrize("parser", ["template", "plan"])
def test_current_parser_version_change_cannot_reinterpret_retained_v1(parser, monkeypatch):
    rows = history(("issued", "held", "claimed", "unknown", "completed"), revoked=True)
    originals = copy.deepcopy(rows)
    expected = capture(rows).canonical_bytes
    owner, name = (
        (current_control, "_template") if parser == "template" else (current_verification, "_plan")
    )

    def current_v2_only(raw):
        assert strict_json(raw)["schema_version"] == 1
        raise ValueError("current_parser_requires_v2")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(owner, name, current_v2_only)
            importlib.reload(product)
            result = capture(rows)
            assert result.canonical_bytes == expected
            assert not result.qualified_for_runtime
            assert rows == originals
    finally:
        importlib.reload(product)


def test_retained_charges_do_not_infer_missing_model_call_balances():
    rows = history(("issued", "held", "claimed", "unknown", "completed"), revoked=True)
    before = copy.deepcopy(rows)
    observation = capture(rows)
    ledger = observation.record["ledgers"][0]
    assert ledger["charged_maxima"] == {"tokens": 50, "tool_calls": 5, "cost_microunits": 10}
    assert "model_calls" not in ledger["charged_maxima"]
    assert "model_calls" not in ledger["caps"]
    assert all(
        set(grant["maximum_charge"]) == {"tokens", "tool_calls", "cost_microunits"}
        for grant in ledger["grants"]
    )
    assert observation.record["complete_allocation_accounting"] is False
    assert observation.qualified_for_runtime is False
    assert rows == before


@pytest.mark.parametrize(
    "field",
    [
        "profile",
        "fixture_manifest_id",
        "allowed_target_scope_ids",
        "expires_at",
        "max_tokens",
        "max_cost_microunits",
        "deadline",
    ],
)
def test_rehashed_grant_substitution_cannot_disagree_with_retained_v1_plan(field):
    rows = history()
    row = rows[0]
    record = strict_json(row["grant_record"])
    if field == "profile":
        record[field] = "foreign"
    elif field in {"max_tokens", "max_cost_microunits"}:
        record["grant"]["budget"][field] += 1
    elif field == "deadline":
        record["grant"]["budget"][field] = "2026-12-04T00:00:39.000000Z"
    elif field == "expires_at":
        record["grant"][field] = "2026-12-04T00:00:59.000000Z"
    elif field == "allowed_target_scope_ids":
        record["grant"][field] = ["foreign"]
    else:
        record["grant"][field] = "foreign"
    row["grant_record"] = canonical_json(record)
    row["grant_sha256"] = digest(row["grant_record"])
    before = copy.deepcopy(rows)
    with pytest.raises(ValueError):
        capture(rows)
    assert rows == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner_visibility", False),
        ("plan_record", None),
        ("operation_context", None),
        ("plan_sha256", "f" * 64),
        ("plan_import_sha256", "f" * 64),
        ("context_sha256", "f" * 64),
        ("plan_generation", 2),
        ("plan_generation", True),
        ("template_sha256", "f" * 64),
        ("operation_tenant_id", "foreign"),
        ("operation_application_project_id", "foreign"),
        ("operation_configuration_id", "foreign"),
        ("operation_operation_id", "foreign"),
        ("operation_environment_id", "foreign"),
        ("operation_principal_id", "foreign"),
        ("operation_kind", "validate"),
        ("operation_revision", 2),
        ("operation_candidate_digest", "f" * 64),
        ("operation_record", b"{}"),
    ],
)
def test_missing_foreign_or_tampered_join_refuses(field, value):
    rows = history()
    rows[0][field] = value
    connection = Connection(rows)
    with pytest.raises(ValueError):
        accounting._capture(connection, "deployment", lambda: None)
    assert connection.closed


@pytest.mark.parametrize(
    "field",
    [
        "operation_id",
        "model_profile_id",
        "target_scope_id",
        "tenant_id",
        "expires_at",
        "budget",
        "fixture_manifest",
    ],
)
def test_rehashed_plan_cannot_change_any_derived_field(field):
    rows = history()
    row = rows[0]
    value = strict_json(row["plan_record"])
    if field == "budget":
        value[field]["max_tokens"] += 1
    elif field == "fixture_manifest":
        value[field]["application_project_id"] = "foreign"
    elif field == "expires_at":
        value[field] = "2099-01-01T00:00:00.000000Z"
    else:
        value[field] = "foreign"
    row["plan_record"] = canonical_json(value)
    row["plan_sha256"] = digest(row["plan_record"])
    with pytest.raises(ValueError):
        capture(rows)


@pytest.mark.parametrize("field", ["max_tokens", "max_cost_microunits", "deadline"])
def test_rehashed_plan_budget_still_requires_exact_historical_template_derivation(field):
    row = history()[0]
    value = strict_json(row["plan_record"])
    if field == "deadline":
        value["budget"][field] = "2026-12-04T00:00:39.000000Z"
    else:
        value["budget"][field] += 1
    row["plan_record"] = canonical_json(value)
    row["plan_sha256"] = row["request_sha256"] = digest(row["plan_record"])
    before = copy.deepcopy(row)
    with pytest.raises(ValueError):
        product._validate(Connection([row]), row, "deployment", lambda: None, {})
    assert row == before


@pytest.mark.parametrize(
    "change",
    [
        "missing-template",
        "wrong-template",
        "duplicate-member",
        "wrong-member",
        "foreign-payload",
        "wrong-revision",
        "unknown-loader-field",
    ],
)
def test_retained_originals_are_required_beyond_matching_digests(change):
    rows = history()
    row = rows[0]
    original = strict_json(row["original"])
    if change == "missing-template":
        original["artifacts"].clear()
    elif change == "wrong-template":
        original["artifacts"]["declared-template"] = base64.b64encode(b"{}").decode()
    elif change in ("duplicate-member", "wrong-member"):
        manifest = strict_json(base64.b64decode(original["bytes"]["raw_manifest"]))
        if change == "duplicate-member":
            manifest["artifacts"].append(copy.deepcopy(manifest["artifacts"][0]))
        else:
            manifest["artifacts"][0]["kind"] = "image"
        original["bytes"]["raw_manifest"] = base64.b64encode(canonical_json(manifest)).decode()
    elif change == "foreign-payload":
        profile = strict_json(base64.b64decode(original["bytes"]["raw_payload"]))
        profile["metadata"]["name"] = "foreign"
        original["bytes"]["raw_payload"] = base64.b64encode(canonical_json(profile)).decode()
    elif change == "wrong-revision":
        original["bytes"]["raw_revision"] = base64.b64encode(b"{}").decode()
    else:
        original["public"]["authorized"] = True
    row["original"] = canonical_json(original)
    row["original_sha256"] = digest(row["original"])
    with pytest.raises(ValueError):
        capture(rows)


@pytest.mark.parametrize(
    "part",
    ["project_revision", "connection_revision", "authority", "approval_document", "admitted_at"],
)
def test_changed_retained_context_refuses_even_with_new_context_pin(part):
    rows = history()
    row = rows[0]
    context = strict_json(row["operation_context"])
    if part == "admitted_at":
        context[part] = "2099-01-01T00:00:00.000000Z"
    else:
        context[part].clear()
    row["operation_context"] = canonical_json(context)
    row["context_sha256"] = digest(row["operation_context"])
    with pytest.raises(ValueError):
        capture(rows)


def test_expired_history_and_mutable_terminal_phase_keep_original_charge():
    rows = history(("completed",), revoked=True)
    record = strict_json(rows[0]["operation_record"])
    record.update(state="failed", blocking_codes=["historical_failure"])
    rows[0].update(operation_record=canonical_json(record), operation_state="failed")
    result = capture(rows)
    assert result.record["ledgers"][0]["charged_maxima"]["tokens"] == 10
    assert not result.qualified_for_runtime


def test_additional_inventory_cost_contains_only_new_original_sources():
    row = history()[0]
    entries = list(product._additional(row, None))
    assert len(entries) == 1 and entries[0][0] == "operation:" + row["operation_id"]
    expected = sum(
        len(v) if type(v) is bytes else len(str(v).encode())
        for k, v in row.items()
        if k.startswith("operation_") and k != "operation_id" and v is not None
    )
    assert entries[0][1] == expected
    assert entries[0][1] > len(row["operation_context"])


def test_reader_has_no_current_actor_or_time_or_effect_path():
    assert list(inspect.signature(product._read).parameters) == [
        "connection",
        "deployment",
        "check",
    ]
    source = inspect.getsource(product)
    assert "_read_probe_operation" not in source and "PublisherAdmission" not in source
    assert "set_config" not in source and "clock_timestamp" not in source
    assert "_derive_plan(" not in source
    assert "FULL OUTER JOIN aep.configuration_verification_grants" in accounting._SQL
    assert "c10_accounting_original" in accounting._SQL


def test_actual_retained_m31_when_present_is_revalidated_and_charged_once():
    row = evidence_row(history()[0])
    result, additional = accounting._capture_details(Connection([row]), "deployment", lambda: None)
    assert result.record["ledgers"]
    assert len(additional) == 2 and "evidence:retained-evidence" in additional
    assert sum(v[0] for v in additional.values()) > len(row["original"])


@pytest.mark.parametrize(
    "field", ["metadata_bytes", "raw_payload", "raw_manifest", "raw_revision", "assembled_profile"]
)
def test_present_m31_original_tampering_cannot_be_ignored(field):
    row = evidence_row(history()[0])
    row["evidence_" + field] = b"{}"
    with pytest.raises(ValueError):
        capture([row])


def test_claim_deadline_must_equal_original_selected_setting_without_current_clock():
    rows = history(("claimed",))
    claim = strict_json(rows[0]["claim"])
    claim["execution_deadline"] = "2026-12-04T00:00:29.000000Z"
    rows[0]["claim"] = canonical_json(claim)
    with pytest.raises(ValueError):
        capture(rows)
