"""One-use Case grant facts and immutable I-09 history.

These functions reconstruct immutable facts, never authorize writes or infer
current funding. Existing model qualification reserves have no Case capacity.
"""

from __future__ import annotations

from ai_support.configuration_admission import _record
from ai_support.contracts import canonical_json, strict_json

from .case_verification_originals import derive
from .case_verification_records import (
    PROFILE,
    SCOPE,
    CaseVerificationFixture,
    CaseVerificationPlan,
    CaseWorkerVerificationArtifact,
)
from .case_verification_schema import OBSERVATION_LIMIT, ORIGINAL_LIMIT
from .configuration_inputs import (
    CanonicalRecord,
    closed,
    digest,
    hex_digest,
    identity,
    integer,
    require,
    timestamp,
    utc,
)
from .configuration_publication import _read_imported_configuration
from .configuration_verification import (
    CompletionReceipt,
    _execution_deadline,
    _grant_budget,
    _reference,
)


def require_participant():
    """The unregistered Case source participant must own *all* mutations.

    A successful model charge or a detached enrollment/installation record is
    insufficient. No current version of the non-model reserve covers this data.
    """
    raise ValueError("case_source_participant_unavailable")


def validate_grant(record):
    value = closed(
        record.record,
        (
            "grant",
            "profile",
            "fence",
            "policy_sha256",
            "fixture_manifest",
            "operation_id",
            "plan_sha256",
            "import_sha256",
            "issued_at",
        ),
    )
    require(value["profile"] == PROFILE)
    fixture = CaseVerificationFixture.from_record(value["fixture_manifest"]).record
    grant = value["grant"]
    _record("ConfigurationVerificationGrant", grant)
    for key in ("policy_sha256", "plan_sha256", "import_sha256"):
        hex_digest(value[key])
    identity(value["operation_id"])
    integer(value["fence"])
    require(all(grant[k] == fixture[k] for k in (*SCOPE[:2], "fixture_manifest_id")))
    require(grant["allowed_target_scope_ids"] == [fixture["application_project_id"]])
    require(grant["allowed_tenant_ids"] == [fixture["tenant_id"]])
    budget = closed(
        grant["budget"],
        (
            "reservation_id",
            "root_ledger_id",
            "max_tokens",
            "max_tool_calls",
            "max_cost_microunits",
            "currency",
            "deadline",
            "max_children",
            "max_parallel_children",
            "max_model_steps",
            "max_model_calls",
        ),
    )
    for key in ("max_model_steps", "max_model_calls", "max_tokens", "max_tool_calls"):
        integer(budget[key])
    require(budget["max_tool_calls"] == budget["max_model_steps"] == 1)
    require(integer(budget["max_children"], 0) == integer(budget["max_parallel_children"], 0) == 0)
    integer(budget["max_cost_microunits"], 0)
    require(budget["currency"] == "USD")
    require(
        timestamp(value["issued_at"])
        < timestamp(budget["deadline"])
        <= timestamp(grant["expires_at"])
    )


def grant_for(original, lease_name, issued_at):
    p = original.plan.record
    s = p["selector"]
    registration = original.original.record["registration"]
    verification_id = "verification:" + digest(
        canonical_json(
            [s["deployment_id"], s["environment_id"], s["operation_id"], original.plan.digest]
        )
    )
    grant = {
        "verification_id": verification_id,
        **{
            k: registration[k]
            for k in (*SCOPE[:2], "configuration_digest", "release_manifest_digest")
        },
        "desired_generation": p["desired_generation"],
        "deployment_lock_id": identity(lease_name),
        "recovery_generation": p["recovery_generation"],
        "fixture_manifest_id": s["fixture_manifest_id"],
        "allowed_tenant_ids": [s["tenant_id"]],
        "allowed_target_scope_ids": [s["application_project_id"]],
        "budget": _grant_budget(
            p,
            reservation_id=p["budget"]["reservation_id"],
            root_ledger=p["budget"]["root_ledger_id"],
        ),
        "expires_at": p["expires_at"],
        "authority_scope": "staged_verification",
        "ordinary_intake": False,
    }
    record = CanonicalRecord(
        canonical_json(
            {
                "grant": grant,
                "profile": PROFILE,
                "fence": original.fence,
                "policy_sha256": digest(original.policy),
                "fixture_manifest": p["fixture"],
                "operation_id": s["operation_id"],
                "plan_sha256": original.plan.digest,
                "import_sha256": p["import_sha256"],
                "issued_at": issued_at,
            }
        )
    )
    validate_grant(record)
    return record


def claim_for(record, state, claimed):
    value = record.record
    require(timestamp(value["issued_at"]) <= claimed)
    cutoff = _execution_deadline(
        record, claimed, value["fixture_manifest"]["deadline_seconds"], claimed
    )
    attempt_id = "attempt:" + digest(
        canonical_json([PROFILE, record.digest, value["grant"]["budget"]["reservation_id"]])
    )
    return {
        "schema_version": 1,
        "attempt_id": attempt_id,
        "reservation": _reference(record, {**state, "revision": 2}).record,
        "claimed_at": utc(claimed),
        "execution_deadline": utc(cutoff),
        "plan_sha256": value["plan_sha256"],
        "grant_sha256": record.digest,
    }


def validate_state(record, state):
    validate_grant(record)
    value = record.record
    stage = state["state"]
    minimum = {"issued": 1, "held": 2, "claimed": 3, "unknown": 4, "completed": 4}[stage]
    revision = integer(state["revision"]) - int(state["revoked_at"] is not None)
    require(revision == minimum or (stage == "completed" and revision == 5))
    require((state["settled_cost_microunits"] is not None) == (stage == "completed"))
    expected = (
        (None, None)
        if stage == "issued"
        else (digest(canonical_json(value["fixture_manifest"])), value["operation_id"])
    )
    require((state["request_sha256"], state["operation_id"]) == expected)
    if stage in ("issued", "held"):
        require(state["claim_receipt"] is None and state["attempt_id"] is None)
        return None
    raw = state["claim_receipt"]
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    claim = claim_for(record, state, timestamp(strict_json(raw)["claimed_at"]))
    require(canonical_json(claim) == raw and state["attempt_id"] == claim["attempt_id"])
    return claim


def _receipt(record, state, report, now):
    """Arithmetic only. Callers also need the exact owner observation join."""
    require(type(report) is CaseWorkerVerificationArtifact)
    claim = validate_state(record, state)
    require(state["state"] in ("claimed", "unknown") and state["revoked_at"] is None)
    grant = record.record["grant"]
    value = report.record
    require(value["grant_sha256"] == record.digest and value["attempt_id"] == claim["attempt_id"])
    require(value["plan_sha256"] == claim["plan_sha256"])
    require(value["reservation_id"] == grant["budget"]["reservation_id"])
    require(value["verification_id"] == grant["verification_id"])
    require(
        timestamp(claim["claimed_at"])
        <= timestamp(value["started_at"])
        <= timestamp(value["observed_at"])
        <= now
        < timestamp(claim["execution_deadline"])
    )
    require(value["cleanup_status"] == "quiescent" and None not in value["accounting"].values())
    require(value["accounting"]["billed_cost_microunits"] == 0)
    body = {
        "verification_id": grant["verification_id"],
        "grant_sha256": digest(canonical_json(grant)),
        "reservation_id": grant["budget"]["reservation_id"],
        "terminal_revision": state["revision"] + 1,
        "evidence_artifact_id": "verification:" + report.digest,
        "evidence_sha256": report.digest,
        "transcript_sha256": value["executor_transcript_sha256"],
        "status": value["status"],
        "cleanup_status": value["cleanup_status"],
        "completed_at": utc(now),
    }
    return CompletionReceipt(
        canonical_json({**body, "receipt_sha256": digest(canonical_json(body))})
    )


def _manifest(record, state, observed, report):
    grant = record.record["grant"]
    return canonical_json(
        {
            "schema_version": 1,
            "profile": PROFILE,
            **{k: grant[k] for k in ("deployment_id", "environment_id", "verification_id")},
            "attempt_id": state["attempt_id"],
            "observation_sha256": digest(observed),
            "observation_bytes": len(observed),
            "report_sha256": report.digest,
            "observations": report.record["observations"],
        }
    )


def _verify_receipt(record, state, receipt, report):
    terminal = integer(receipt.record["terminal_revision"])
    require(
        state["state"] == "completed"
        and terminal == state["revision"] - int(state["revoked_at"] is not None)
    )
    previous = {
        **state,
        "state": "unknown" if terminal == 5 else "claimed",
        "revision": terminal - 1,
        "revoked_at": None,
        "settled_cost_microunits": None,
    }
    expected = _receipt(record, previous, report, timestamp(receipt.record["completed_at"]))
    require(receipt.canonical_bytes == expected.canonical_bytes)
    require(
        integer(state["settled_cost_microunits"], 0)
        == report.record["accounting"]["billed_cost_microunits"]
    )


def _original(connection, record):
    v = record.record
    g = v["grant"]
    key = g["deployment_id"], g["environment_id"], v["operation_id"]
    row = connection.execute(
        "SELECT p.record,p.record_sha256,p.template_bytes,p.template_sha256,p.context_sha256,p.import_sha256,p.generation,"
        "o.record,o.record_sha256 FROM aep.configuration_verification_plans p "
        "JOIN aep.configuration_case_verification_originals o USING(deployment_id,environment_id,operation_id) "
        "WHERE p.deployment_id=%s AND p.environment_id=%s AND p.operation_id=%s",
        key,
    ).fetchone()
    require(row is not None and len(row[0]) <= 65536 and len(row[7]) <= ORIGINAL_LIMIT)
    plan = CaseVerificationPlan(row[0])
    retained = CanonicalRecord(row[7])
    require(plan.digest == row[1] == v["plan_sha256"] and retained.digest == row[8])
    require(plan.record["selector"]["operation_id"] == v["operation_id"])
    require(row[5] == v["import_sha256"] and row[6] == g["desired_generation"])
    imported = _read_imported_configuration(
        connection, deployment_id=key[0], environment_id=key[1], generation=row[6]
    )
    original = derive(
        imported, plan.record["selector"], retained.record["issuer"], retained.record["data"]
    )
    require(original.plan == plan and original.template == row[2] and digest(row[2]) == row[3])
    require(original.original == retained and original.context_sha256 == row[4])
    require(grant_for(original, g["deployment_lock_id"], v["issued_at"]) == record)
    return original


def _observation(connection, original, record, state, *, writing=False):
    from .case_verification_observer import _render

    claim = validate_state(record, state)
    g = record.record["grant"]
    row = connection.execute(
        "SELECT operation_id,attempt_id,record,record_sha256,report,report_sha256 "
        "FROM aep.configuration_case_verification_observations "
        "WHERE deployment_id=%s AND environment_id=%s AND verification_id=%s",
        (g["deployment_id"], g["environment_id"], g["verification_id"]),
    ).fetchone()
    if row is None:
        require(state["state"] not in ("unknown", "completed"), "case_observation_missing")
        return None
    require(
        (state["state"] in ("unknown", "completed") or (writing and state["state"] == "claimed"))
        and row[:2] == (state["operation_id"], state["attempt_id"])
    )
    raw = row[2]
    require(type(raw) is bytes and 0 < len(raw) <= OBSERVATION_LIMIT and digest(raw) == row[3])
    value = strict_json(raw, max_bytes=OBSERVATION_LIMIT)
    require(canonical_json(value) == raw)
    report = _render(original, record, claim, value)
    require(report.canonical_bytes == row[4] and report.digest == row[5])
    return raw, report


def verify_completed(connection, record, state, receipt, report):
    result = _observation(connection, _original(connection, record), record, state)
    require(result is not None)
    raw, artifact = result
    require(artifact.canonical_bytes == report)
    _verify_receipt(record, state, receipt, artifact)
    g = record.record["grant"]
    row = connection.execute(
        "SELECT artifacts,artifacts_sha256 FROM aep.configuration_verification_completions "
        "WHERE deployment_id=%s AND environment_id=%s AND verification_id=%s AND reservation_id=%s",
        (
            g["deployment_id"],
            g["environment_id"],
            g["verification_id"],
            g["budget"]["reservation_id"],
        ),
    ).fetchone()
    expected = _manifest(record, state, raw, artifact)
    require(row == (expected, digest(expected)))


def history(connection, row):
    """Read additional Case data only for an exact Case plan/grant pair."""
    from .configuration_verification import _grant

    record, state = _grant(
        (
            row["grant_record"],
            row["grant_sha256"],
            row["state"],
            row["reservation_revision"],
            row["reservation_request_sha256"],
            row["reservation_operation_id"],
            row["attempt_id"],
            row["claim"],
            row["revoked_at"],
            row["settled_cost"],
        )
    )
    validate_state(record, state)
    original = _original(connection, record)
    require(
        original.plan.canonical_bytes == row["plan_record"]
        and original.context_sha256 == row["context_sha256"]
    )
    sources = [
        (
            "case_original:" + row["operation_id"],
            len(original.original.canonical_bytes),
            original.original.digest,
        )
    ]
    result = _observation(connection, original, record, state)
    if result is not None:
        raw, report = result
        size = len(raw) + len(report.canonical_bytes)
        sources.append(
            (
                "case_observation:" + state["attempt_id"],
                size,
                digest(canonical_json([digest(raw), report.digest])),
            )
        )
        if state["state"] == "completed":
            require(report.canonical_bytes == row["report"])
            require(digest(_manifest(record, state, raw, report)) == row["artifacts_actual_sha256"])
    return sources


def _finishing(phase, owner, record, state):
    from .case_verification import _attempt, _check_phase

    _check_phase(phase)
    active = _attempt(owner)
    require(active.invocation is phase.invocation and active.consumed and not active.dispatching)
    require(active.claim is not None and active.claim == state["claim_receipt"])
    require(validate_state(record, state) is not None and state["revoked_at"] is None)
    require(record.record["plan_sha256"] == active.original.plan.digest)
    return active


def _store_observation(phase, owner, record, state):
    active = _finishing(phase, owner, record, state)
    require(state["state"] == "claimed" and active.observation is not None)
    raw, report = active.observation
    connection = phase.connection
    g = record.record["grant"]
    connection.execute(
        "INSERT INTO aep.configuration_case_verification_observations(deployment_id,environment_id,verification_id,"
        "attempt_id,operation_id,record,record_sha256,report,report_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            g["deployment_id"],
            g["environment_id"],
            g["verification_id"],
            state["attempt_id"],
            state["operation_id"],
            raw,
            digest(raw),
            report.canonical_bytes,
            report.digest,
        ),
    )


def _settle(phase, owner, record, state):
    from .registry import _clock

    active = _finishing(phase, owner, record, state)
    connection = phase.connection
    # Even the freshly generated report must reproduce exactly from the
    # immutable observation inserted in this same transaction.
    result = _observation(connection, active.original, record, state, writing=True)
    require(result is not None)
    if state["state"] == "claimed":
        require(result == active.observation)
    raw, report = result

    receipt = _receipt(record, state, report, _clock(connection))
    manifest = _manifest(record, state, raw, report)
    g = record.record["grant"]
    connection.execute(
        "INSERT INTO aep.configuration_verification_completions(deployment_id,environment_id,verification_id,"
        "reservation_id,record,record_sha256,report,report_sha256,artifacts,artifacts_sha256) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            g["deployment_id"],
            g["environment_id"],
            g["verification_id"],
            g["budget"]["reservation_id"],
            receipt.canonical_bytes,
            receipt.digest,
            report.canonical_bytes,
            report.digest,
            manifest,
            digest(manifest),
        ),
    )
    updated = connection.execute(
        "UPDATE aep.configuration_verification_grants SET state='completed',settled_cost_microunits=%s,"
        "reservation_revision=reservation_revision+1 WHERE verification_id=%s AND state=%s "
        "AND reservation_revision=%s AND attempt_id=%s AND revoked_at IS NULL",
        (
            report.record["accounting"]["billed_cost_microunits"],
            g["verification_id"],
            state["state"],
            state["revision"],
            state["attempt_id"],
        ),
    )
    require(updated.rowcount == 1)
    return receipt
