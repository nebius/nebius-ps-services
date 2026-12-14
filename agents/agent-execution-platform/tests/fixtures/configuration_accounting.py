"""Declared historical rows only; no issued grant or authentic completion proof."""

import base64
from datetime import timedelta

from psycopg import sql
from tests.unit.test_configuration_verification import NOW, grant, report_value
from tests.unit.test_foundation_contract import budget_policy

from ai_support.contracts import canonical_json
from ai_support.deployment_control import configuration_verification as verification
from ai_support.deployment_control.configuration_inputs import CanonicalRecord, digest, utc


def history(states=("issued",), *, deployment="deployment", environments=None, revoked=False):
    policy = budget_policy()
    policy["deployment_id"] = deployment
    allocations = {"tokens": 1000000, "tool_calls": 200000, "cost_microunits": 300000}
    for dimension in policy["dimensions"]:
        maximum = allocations.get(dimension["dimension"], 1000)
        dimension["tenant_limit"] = maximum
        dimension["domain_allocations"] = {
            "application_db": maximum,
            "knowledge_db": 0,
            "memory_db": 0,
        }
    raw_policy = canonical_json(policy)
    original = canonical_json(
        {
            "bytes": {"raw_tenant_budget_policy": base64.b64encode(raw_policy).decode()},
            "public": {},
            "artifacts": {},
        }
    )
    environments = environments or ["environment"] * len(states)
    rows = []
    for index, (state, environment) in enumerate(zip(states, environments, strict=True)):
        key = deployment + ":" + str(index)
        root = verification._budget_identity(policy, environment)
        imported = canonical_json(
            {
                "deployment_id": deployment,
                "environment_id": environment,
                "desired_revision": {
                    "repository_binding_id": "repository",
                    "environment_id": environment,
                    "configuration_digest": "b" * 64,
                    "commit_sha": "a" * 40,
                    "generation": 1,
                    "review_evidence_id": "review",
                },
                "policy_sha256": digest(raw_policy),
                "release_manifest_digest": "a" * 64,
                "recovery_generation": "recovery",
            }
        )
        value = grant()
        value.update(
            deployment_id=deployment,
            environment_id=environment,
            verification_id="verification-" + key,
            allowed_tenant_ids=[policy["tenant_id"]],
        )
        value["budget"].update(
            reservation_id="reservation-" + key,
            root_ledger_id=root,
            max_tokens=10,
            max_cost_microunits=2,
        )
        operation = "operation-" + key
        plan_hash = digest(canonical_json(["declared-plan", key]))
        record = CanonicalRecord(
            canonical_json(
                {
                    "grant": value,
                    "profile": verification.MODEL_PROFILE,
                    "fence": 1,
                    "policy_sha256": digest(raw_policy),
                    "operation_id": operation,
                    "fixture_manifest": {"request_sha256": "d" * 64},
                    "plan_sha256": plan_hash,
                    "import_sha256": digest(imported),
                    "issued_at": utc(NOW),
                }
            )
        )
        claimed = state in ("claimed", "unknown", "completed")
        status = {
            "state": state,
            "revision": {"issued": 1, "held": 2, "claimed": 3, "unknown": 4, "completed": 4}[state],
            "request_sha256": None if state == "issued" else "d" * 64,
            "operation_id": None if state == "issued" else operation,
            "attempt_id": "attempt-" + key if claimed else None,
            "claim_receipt": None,
            "revoked_at": None,
            "settled_cost_microunits": 0 if state == "completed" else None,
        }
        if claimed:
            status["claim_receipt"] = canonical_json(
                {
                    "schema_version": 1,
                    "attempt_id": status["attempt_id"],
                    "reservation": verification._reference(
                        record, {**status, "revision": 2}
                    ).record,
                    "claimed_at": utc(NOW + timedelta(seconds=1)),
                    "execution_deadline": utc(NOW + timedelta(seconds=30)),
                    "plan_sha256": plan_hash,
                    "grant_sha256": record.digest,
                }
            )
        receipt = report = None
        artifacts = canonical_json({"declared_synthetic_history": key})
        if state == "completed":
            report_value_now = report_value()
            report_value_now.update(
                verification_id=value["verification_id"],
                reservation_id=value["budget"]["reservation_id"],
                operation_id=operation,
            )
            report = CanonicalRecord(canonical_json(report_value_now))
            receipt = verification._completion(
                record,
                {**status, "state": "claimed", "revision": 3, "settled_cost_microunits": None},
                report,
                NOW + timedelta(seconds=20),
            )
        if revoked:
            status["revoked_at"] = NOW + timedelta(seconds=25)
            status["revision"] += 1
        row = {
            "bounded": True,
            "grant_present": True,
            "import_present": True,
            "completion_present": state == "completed",
            "root": root,
            "policy_sha256": digest(raw_policy),
            "environment": environment,
            "verification_id": value["verification_id"],
            "operation_id": operation,
            "request_sha256": plan_hash,
            "generation": 1,
            "reservation_id": value["budget"]["reservation_id"],
            "reservation_revision": status["revision"],
            "reservation_request_sha256": status["request_sha256"],
            "reservation_operation_id": status["operation_id"],
            "attempt_id": status["attempt_id"],
            "state": state,
            "claim": status["claim_receipt"],
            "revoked_at": status["revoked_at"],
            "settled_cost": status["settled_cost_microunits"],
            "grant_record": record.canonical_bytes,
            "grant_sha256": record.digest,
            "import_record": imported,
            "import_sha256": digest(imported),
            "original": original,
            "original_sha256": digest(original),
            "configuration_digest": "b" * 64,
            "completion_reservation_id": value["budget"]["reservation_id"] if receipt else None,
            "completion_record": receipt.canonical_bytes if receipt else None,
            "completion_sha256": receipt.digest if receipt else None,
            "report": report.canonical_bytes if report else None,
            "report_sha256": report.digest if report else None,
            "artifacts_sha256": digest(artifacts) if receipt else None,
            "artifacts_actual_sha256": digest(artifacts) if receipt else None,
            "max_tokens": 1000000,
            "max_calls": 200000,
            "max_cost": 300000,
            "tokens": 10 * len(states),
            "calls": len(states),
            "cost": 2 * len(states),
            "_artifacts": artifacts,
        }
        row["source_bytes"] = sum(
            len(value.encode() if isinstance(value, str) else value)
            for name, value in row.items()
            if name != "_artifacts" and isinstance(value, bytes | str)
        )
        rows.append(row)
    return rows


def _insert(connection, table, values):
    connection.execute(
        sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, values)),
            sql.SQL(",").join(sql.Placeholder() for _ in values),
        ),
        tuple(values.values()),
    )


def seed(connection, rows, *, deployment="deployment"):
    """Fixture setup before a declared read trial; never edit platform identity."""
    roots, imports = set(), set()
    for row in rows:
        if row["root"] not in roots:
            roots.add(row["root"])
            _insert(
                connection,
                "configuration_verification_budgets",
                {
                    "deployment_id": deployment,
                    "root_ledger_id": row["root"],
                    "policy_sha256": row["policy_sha256"],
                    **{
                        key: row[key]
                        for key in (
                            "max_tokens",
                            "max_calls",
                            "max_cost",
                            "tokens",
                            "calls",
                            "cost",
                        )
                    },
                },
            )
        key = row["environment"], row["generation"]
        if key not in imports:
            imports.add(key)
            _insert(
                connection,
                "configuration_publication_imports",
                {
                    "deployment_id": deployment,
                    "environment_id": row["environment"],
                    "record": row["import_record"],
                    "record_sha256": row["import_sha256"],
                    "generation": row["generation"],
                    "operation_id": "import-" + deployment + ":" + row["environment"],
                    "request_sha256": "a" * 64,
                    "configuration_digest": row["configuration_digest"],
                    "original_inputs": row["original"],
                    "original_inputs_sha256": row["original_sha256"],
                },
            )
        _insert(
            connection,
            "configuration_verification_grants",
            {
                "deployment_id": deployment,
                "environment_id": row["environment"],
                "record": row["grant_record"],
                "record_sha256": row["grant_sha256"],
                "root_ledger_id": row["root"],
                "claim_receipt": row["claim"],
                "settled_cost_microunits": row["settled_cost"],
                **{
                    key: row[key]
                    for key in (
                        "verification_id",
                        "operation_id",
                        "request_sha256",
                        "generation",
                        "reservation_id",
                        "reservation_revision",
                        "reservation_request_sha256",
                        "reservation_operation_id",
                        "state",
                        "attempt_id",
                        "revoked_at",
                    )
                },
            },
        )
        if row["completion_present"]:
            _insert(
                connection,
                "configuration_verification_completions",
                {
                    "deployment_id": deployment,
                    "environment_id": row["environment"],
                    "record": row["completion_record"],
                    "record_sha256": row["completion_sha256"],
                    "verification_id": row["verification_id"],
                    "reservation_id": row["completion_reservation_id"],
                    "report": row["report"],
                    "report_sha256": row["report_sha256"],
                    "artifacts": row["_artifacts"],
                    "artifacts_sha256": row["artifacts_sha256"],
                },
            )
