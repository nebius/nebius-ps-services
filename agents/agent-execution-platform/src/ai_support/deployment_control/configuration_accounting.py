"""Bounded historical C10 accounting; no current allocation or spending authority."""

from __future__ import annotations

import base64
from contextlib import closing
from dataclasses import dataclass

from ai_support.configuration import _tenant_budget_policy
from ai_support.configuration_admission import _record
from ai_support.contracts import canonical_json, strict_json

from . import configuration_accounting_provenance as provenance
from .case_verification_records import PROFILE as CASE_PROFILE
from .configuration_inputs import (
    CanonicalRecord,
    closed,
    digest,
    hex_digest,
    integer,
    require,
    timestamp,
    utc,
)
from .configuration_verification import (
    CompletionReceipt,
    VerificationReservationRef,
    _application_budget_caps,
    _budget_identity,
    _completion,
    _grant,
)

_MIB = 1024**2
_MAX_ROWS = 1024
_MAX_SOURCE_BYTES = 64 * _MIB
_DIMENSIONS = ("tokens", "tool_calls", "cost_microunits")
_TEXT = {
    "root": "b.root_ledger_id",
    "policy_sha256": "b.policy_sha256",
    "environment": "g.environment_id",
    "verification_id": "g.verification_id",
    "operation_id": "g.operation_id",
    "request_sha256": "g.request_sha256",
    "reservation_id": "g.reservation_id",
    "reservation_request_sha256": "g.reservation_request_sha256",
    "reservation_operation_id": "g.reservation_operation_id",
    "attempt_id": "g.attempt_id",
    "state": "g.state",
    "grant_sha256": "g.record_sha256",
    "import_sha256": "i.record_sha256",
    "original_sha256": "i.original_inputs_sha256",
    "configuration_digest": "i.configuration_digest",
    "completion_reservation_id": "c.reservation_id",
    "completion_sha256": "c.record_sha256",
    "report_sha256": "c.report_sha256",
    "artifacts_sha256": "c.artifacts_sha256",
}
_BLOBS = {
    "grant_record": ("g.record", _MIB),
    "claim": ("g.claim_receipt", _MIB),
    "import_record": ("i.record", _MIB),
    "original": ("i.original_inputs", 32 * _MIB),
    "completion_record": ("c.record", _MIB),
    "report": ("c.report", 2 * _MIB),
}
_NUMBERS = {
    "max_tokens": "b.max_tokens",
    "max_calls": "b.max_calls",
    "max_cost": "b.max_cost",
    "tokens": "b.tokens",
    "calls": "b.calls",
    "cost": "b.cost",
    "generation": "g.generation",
    "reservation_revision": "g.reservation_revision",
    "settled_cost": "g.settled_cost_microunits",
}
_TEXT.update(provenance.TEXT)
_BLOBS.update(provenance.BLOBS)
_NUMBERS.update(provenance.NUMBERS)

# Only fixed source-owned expressions enter this SQL. A rejected field remains
# represented by bounded=false; no predicate silently drops malformed history.
_BOUNDS = " AND ".join(
    [f"coalesce(char_length({column})<=512,true)" for column in _TEXT.values()]
    + [f"coalesce(octet_length({column})<={limit},true)" for column, limit in _BLOBS.values()]
    + [f"coalesce(octet_length(c.artifacts)<={8 * _MIB},true)"]
)
_SOURCE_BYTES = "+".join(
    f"coalesce(octet_length({column})::bigint,0)"
    for column in (*_TEXT.values(), *(column for column, _ in _BLOBS.values()))
)
_SOURCE_BYTES += "+coalesce(octet_length(o.revision::text),0)+coalesce(octet_length(to_char(o.send_claimed_at AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')),0)"
_BOUNDS += f" AND ({_SOURCE_BYTES})<={_MAX_SOURCE_BYTES}"
_COLUMNS = ",".join(
    [f"CASE WHEN limits.bounded THEN {column} END AS {name}" for name, column in _TEXT.items()]
    + [
        f"CASE WHEN limits.bounded THEN {column} END AS {name}"
        for name, (column, _) in _BLOBS.items()
    ]
    + [f"{column} AS {name}" for name, column in _NUMBERS.items()]
)
_SQL = f"""
SELECT limits.bounded,({_SOURCE_BYTES}) AS source_bytes,{_COLUMNS},
       g.verification_id IS NOT NULL AS grant_present,
       i.generation IS NOT NULL AS import_present,
       c.verification_id IS NOT NULL AS completion_present,
       g.revoked_at,
       {provenance.VISIBILITY} AS owner_visibility,
       to_char(o.send_claimed_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS operation_send_claimed_at,
       CASE WHEN limits.bounded THEN encode(sha256(c.artifacts),'hex') END AS artifacts_actual_sha256
FROM aep.configuration_verification_budgets b
FULL OUTER JOIN aep.configuration_verification_grants g
  ON g.deployment_id=b.deployment_id AND g.root_ledger_id=b.root_ledger_id
LEFT JOIN aep.configuration_publication_imports i
  ON i.deployment_id=g.deployment_id AND i.environment_id=g.environment_id
  AND i.generation=g.generation
LEFT JOIN aep.configuration_verification_completions c
  ON c.deployment_id=g.deployment_id AND c.environment_id=g.environment_id
  AND c.verification_id=g.verification_id
{provenance.JOINS}
CROSS JOIN LATERAL (SELECT {_BOUNDS} AS bounded) limits
WHERE coalesce(b.deployment_id,g.deployment_id)=%s
LIMIT %s
"""


@dataclass(frozen=True, slots=True, repr=False)
class ConfigurationBudgetObservation(CanonicalRecord):
    """Detached private history, never authority to publish, refund or dispatch."""

    @property
    def qualified_for_runtime(self):
        return False


def _identity(value):
    require(type(value) is str and 1 <= len(value) <= 512 and "\x00" not in value)
    value.encode("utf-8", errors="strict")
    return value


def _canonical(raw, expected, *, maximum=_MIB):
    require(type(raw) is bytes and 0 < len(raw) <= maximum)
    require(digest(raw) == hex_digest(expected))
    value = strict_json(raw, max_bytes=maximum)
    require(canonical_json(value) == raw)
    return value


def _policy(row, deployment):
    imported = _canonical(row["import_record"], row["import_sha256"])
    original = _canonical(row["original"], row["original_sha256"], maximum=32 * _MIB)
    closed(original, ("bytes", "public", "artifacts"))
    encoded = original["bytes"]["raw_tenant_budget_policy"]
    require(type(encoded) is str and 0 < len(encoded) <= 4 * ((_MIB + 2) // 3))
    raw = base64.b64decode(encoded, validate=True)
    policy = _canonical(raw, row["policy_sha256"])
    _record("TenantBudgetPolicy", policy)
    _tenant_budget_policy(policy)
    for key in ("deployment_id", "tenant_id", "policy_id", "window_id"):
        _identity(policy[key])
    desired = imported["desired_revision"]
    require(
        policy["deployment_id"] == imported["deployment_id"] == deployment
        and imported["environment_id"] == desired["environment_id"] == row["environment"]
        and desired["generation"] == row["generation"]
        and desired["configuration_digest"] == row["configuration_digest"]
        and imported["policy_sha256"] == row["policy_sha256"]
        and _budget_identity(policy, row["environment"]) == row["root"]
    )
    return policy, imported


def _claim(record, state):
    value, grant = record.record, record.record["grant"]
    if value["profile"] == CASE_PROFILE:
        from .case_verification_accounting import validate_state

        validate_state(record, state)
        return
    minimum = {"issued": 1, "held": 2, "claimed": 3, "unknown": 4, "completed": 4}
    require(state["revision"] >= minimum[state["state"]] + int(state["revoked_at"] is not None))
    issued = state["state"] == "issued"
    require((state["request_sha256"] is None) == issued)
    require((state["operation_id"] is None) == issued)
    if not issued:
        require(state["operation_id"] == value["operation_id"])
        require(state["request_sha256"] == value["fixture_manifest"]["request_sha256"])
        hex_digest(state["request_sha256"])
    claimed = state["state"] in ("claimed", "unknown", "completed")
    require((state["attempt_id"] is not None) == claimed)
    require((state["claim_receipt"] is not None) == claimed)
    if claimed:
        _identity(state["attempt_id"])
        claim = closed(
            CanonicalRecord(state["claim_receipt"]).record,
            (
                "schema_version",
                "attempt_id",
                "reservation",
                "claimed_at",
                "execution_deadline",
                "plan_sha256",
                "grant_sha256",
            ),
        )
        require(type(claim["schema_version"]) is int and claim["schema_version"] == 1)
        require(
            claim["attempt_id"] == state["attempt_id"]
            and claim["grant_sha256"] == record.digest
            and claim["plan_sha256"] == value["plan_sha256"]
        )
        reservation = VerificationReservationRef(canonical_json(claim["reservation"])).record
        require(
            reservation["deployment_id"] == grant["deployment_id"]
            and reservation["environment_id"] == grant["environment_id"]
            and reservation["verification_id"] == grant["verification_id"]
            and reservation["reservation_id"] == grant["budget"]["reservation_id"]
            and reservation["reservation_revision"] == 2
            and reservation["grant_sha256"] == digest(canonical_json(grant))
            and reservation["request_sha256"] == state["request_sha256"]
        )
        claimed_at, deadline = (
            timestamp(claim["claimed_at"]),
            timestamp(claim["execution_deadline"]),
        )
        require(claimed_at < deadline <= timestamp(grant["expires_at"]))
        require(deadline <= timestamp(grant["budget"]["deadline"]))


def _completed(row, record, state):
    completed = state["state"] == "completed"
    require(row["completion_present"] == completed)
    require((state["settled_cost_microunits"] is not None) == completed)
    if not completed:
        return None
    receipt = CompletionReceipt(row["completion_record"])
    require(receipt.digest == hex_digest(row["completion_sha256"]))
    value = receipt.record
    require(
        4 <= value["terminal_revision"] <= state["revision"] - int(state["revoked_at"] is not None)
    )
    require(row["completion_reservation_id"] == record.record["grant"]["budget"]["reservation_id"])
    report = CanonicalRecord(row["report"])
    require(report.digest == hex_digest(row["report_sha256"]))
    require(hex_digest(row["artifacts_sha256"]) == row["artifacts_actual_sha256"])
    if record.record["profile"] == CASE_PROFILE:
        from .case_verification_accounting import _verify_receipt
        from .case_verification_records import CaseWorkerVerificationArtifact

        artifact = CaseWorkerVerificationArtifact(report.canonical_bytes)
        _verify_receipt(record, state, receipt, artifact)
        return {
            "receipt_sha256": receipt.digest,
            "report_sha256": artifact.digest,
            "completed_at": value["completed_at"],
            "terminal_revision": value["terminal_revision"],
            "measured_usage": artifact.record["accounting"],
        }
    # Revalidate the fixed producer's historical report/receipt arithmetic only.
    # No live verifier, signature subprocess or provider observation runs here.
    previous = {
        **state,
        "state": "claimed",
        "revision": value["terminal_revision"] - 1,
        "settled_cost_microunits": None,
    }
    expected = _completion(record, previous, report, timestamp(value["completed_at"]))
    require(expected.canonical_bytes == receipt.canonical_bytes)
    usage = report.record["usage"]
    require(integer(state["settled_cost_microunits"], 0) == usage["billed_cost_microunits"])
    return {
        "receipt_sha256": receipt.digest,
        "report_sha256": report.digest,
        "completed_at": value["completed_at"],
        "terminal_revision": value["terminal_revision"],
        "measured_usage": {
            key: usage[key]
            for key in ("total_input_tokens", "output_tokens", "billed_cost_microunits")
        },
    }


def _row(row, deployment):
    require(row["bounded"] is True and row["grant_present"] and row["import_present"])
    for name in ("root", "environment", "verification_id", "operation_id", "reservation_id"):
        _identity(row[name])
    integer(row["generation"])
    caps = tuple(integer(row[name], 0) for name in ("max_tokens", "max_calls", "max_cost"))
    charges = tuple(integer(row[name], 0) for name in ("tokens", "calls", "cost"))
    require(all(amount <= cap for amount, cap in zip(charges, caps, strict=True)))
    policy, imported = _policy(row, deployment)
    require(_application_budget_caps(policy) == caps)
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
    grant, budget = value["grant"], value["grant"]["budget"]
    integer(value["fence"])
    timestamp(value["issued_at"])
    require(
        value["policy_sha256"] == row["policy_sha256"]
        and value["operation_id"] == row["operation_id"]
        and value["plan_sha256"] == hex_digest(row["request_sha256"])
        and value["import_sha256"] == row["import_sha256"]
        and grant["deployment_id"] == deployment
        and grant["environment_id"] == row["environment"]
        and grant["verification_id"] == row["verification_id"]
        and grant["desired_generation"] == row["generation"]
        and grant["configuration_digest"] == row["configuration_digest"]
        and grant["release_manifest_digest"] == imported["release_manifest_digest"]
        and grant["recovery_generation"] == imported["recovery_generation"]
        and grant["allowed_tenant_ids"] == [policy["tenant_id"]]
        and budget["root_ledger_id"] == row["root"]
        and budget["reservation_id"] == row["reservation_id"]
        and budget["max_tool_calls"] == 1
    )
    _claim(record, state)
    maxima = (integer(budget["max_tokens"], 0), 1, integer(budget["max_cost_microunits"], 0))
    ledger = {
        "root_ledger_id": row["root"],
        "tenant_id": policy["tenant_id"],
        "policy_id": policy["policy_id"],
        "window_id": policy["window_id"],
        "policy_revision": policy["revision"],
        "policy_sha256": row["policy_sha256"],
        "caps": dict(zip(_DIMENSIONS, caps, strict=True)),
        "charged_maxima": dict(zip(_DIMENSIONS, charges, strict=True)),
    }
    observation = {
        "verification_id": row["verification_id"],
        "environment_id": row["environment"],
        "generation": row["generation"],
        "reservation_id": row["reservation_id"],
        "reservation_revision": state["revision"],
        "state": state["state"],
        "revoked_at": utc(state["revoked_at"]) if state["revoked_at"] is not None else None,
        "expires_at": grant["expires_at"],
        "grant_sha256": record.digest,
        "import_sha256": row["import_sha256"],
        "original_inputs_sha256": row["original_sha256"],
        "maximum_charge": dict(zip(_DIMENSIONS, maxima, strict=True)),
        "completion": _completed(row, record, state),
    }
    return ledger, observation


def _capture_details(connection, deployment, check):
    """Private SQL-only operation inside the original owner's transaction."""
    _identity(deployment)
    ledgers, seen, reservations, additional = {}, set(), set(), {}
    with closing(provenance._read(connection, deployment, check)) as rows:
        for index, (row, ledger, grant, evidence) in enumerate(rows):
            for key, cost, fingerprint in provenance._additional(row, evidence):
                require(key not in additional or additional[key] == (cost, fingerprint))
                additional[key] = (cost, fingerprint)
            require(len(additional) + index + 1 <= 4096)
            require(
                grant["verification_id"] not in seen and grant["reservation_id"] not in reservations
            )
            seen.add(grant["verification_id"])
            reservations.add(grant["reservation_id"])
            root = ledger["root_ledger_id"]
            if root not in ledgers:
                ledgers[root] = (ledger, [])
            require(ledgers[root][0] == ledger)
            ledgers[root][1].append(grant)
            del row
    check()
    result = []
    for root in sorted(ledgers):
        ledger, grants = ledgers[root]
        for dimension in _DIMENSIONS:
            require(
                sum(grant["maximum_charge"][dimension] for grant in grants)
                == ledger["charged_maxima"][dimension]
            )
        result.append(
            {**ledger, "grants": sorted(grants, key=lambda item: item["verification_id"])}
        )
    observation = ConfigurationBudgetObservation(
        canonical_json(
            {
                "schema_version": 1,
                "deployment_id": deployment,
                "coverage": "retained_c10_maxima_only",
                "complete_allocation_accounting": False,
                "qualified_for_runtime": False,
                "ledgers": result,
            }
        )
    )

    return observation, additional


def _capture(connection, deployment, check):
    """Original-owned historical observation; detached results grant no authority."""
    return _capture_details(connection, deployment, check)[0]
