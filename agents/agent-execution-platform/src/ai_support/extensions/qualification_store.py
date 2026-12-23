"""Original-worker qualification of the retained instruction-only carrier."""

from __future__ import annotations

from psycopg import DatabaseError
from psycopg.types.json import Jsonb

from ai_support.domain import fail, identifier
from ai_support.extensions.installation_store import (
    InstallationStore,
    location,
    one,
    permission,
    permissions,
)
from ai_support.extensions.installation_types import MAX_REVISION, PROFILE
from ai_support.extensions.qualification_types import (
    QUALIFICATION_SCOPE,
    check_qualification_summary,
)

CHECKS = (
    "carrier_custody",
    "archive_structure",
    "complete_inventory",
    "instruction_text",
    "entrypoints",
    "dependency_order",
)
NOT_APPLICABLE = ("mcp_discovery", "script_execution", "hook_events")


class QualificationStore(InstallationStore):
    purpose = "test"
    claim_table = "extension_qualification_claims"
    observation_table = "extension_qualification_observations"

    def admit_test(self, request, scope, installation_id, value, worker):
        work = None
        with self.authorized(request, scope, "test") as (db, session, key):

            def produce(_digest):
                nonlocal work
                pool, upload, head = self.locked(db, scope, installation_id)
                now = self.fresh(db, session)
                record = self.record(db, head)
                if (
                    head["revision"] != value["expected_revision"]
                    or head["revision"] > MAX_REVISION - 2
                    or record["state"] != "validated"
                    or value["package_digest"] != head["manifest_digest"]
                    or record["package_digest"] != head["manifest_digest"]
                    or value["policy_revision"] != 1
                    or record["policy_revision"] != 1
                    or record["access"]["execution_profile_id"] != PROFILE
                ):
                    fail(409)
                self.retained(db, scope, head, upload)
                validated = one(
                    db,
                    "SELECT c.worker FROM aep.extension_validation_claims c "
                    "JOIN aep.extension_validation_observations o USING(tenant_id,worker) "
                    "WHERE c.tenant_id=%s AND c.application_project_id IS NOT DISTINCT FROM %s "
                    "AND o.application_project_id IS NOT DISTINCT FROM c.application_project_id "
                    "AND c.installation_id=%s AND c.revision=%s AND o.state='validated' "
                    "AND c.manifest_digest=%s AND c.artifact_id=%s AND c.artifact_version=%s",
                    (
                        *scope,
                        installation_id,
                        head["revision"] - 1,
                        head["manifest_digest"],
                        upload["artifact_id"],
                        upload["version"],
                    ),
                )
                if validated is None:
                    fail(409)
                transfer = self.uploads.claim(db, pool, scope, upload, "test", now, worker)
                admitted = self.append(
                    db,
                    scope,
                    head,
                    {
                        "state": "testing",
                        "reason_code": "instruction_only_testing",
                        "bundle_digest": None,
                        "evidence_ids": [],
                    },
                    now,
                )
                db.execute(
                    "INSERT INTO aep.extension_qualification_claims "
                    "(tenant_id,application_project_id,worker,installation_id,revision,"
                    "validated_revision,validation_worker,artifact_id,artifact_version,artifact_size,"
                    "carrier_digest,manifest_digest,principal_id,policy_revision,profile,created_at,deadline) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        *scope,
                        worker,
                        installation_id,
                        admitted["revision"],
                        head["revision"],
                        validated["worker"],
                        upload["artifact_id"],
                        upload["version"],
                        upload["intent"]["size_bytes"],
                        head["carrier_digest"],
                        head["manifest_digest"],
                        session["principal_id"],
                        1,
                        PROFILE,
                        now,
                        transfer["deadline"],
                    ),
                )
                work = {
                    **transfer,
                    "installation_id": installation_id,
                    "revision": admitted["revision"],
                    "manifest_bytes": bytes(head["manifest_bytes"]),
                    "manifest_digest": head["manifest_digest"],
                    "principal_id": session["principal_id"],
                }
                return 202, admitted, location(scope, installation_id)

            result = self.domain.admitted(
                db,
                session,
                key,
                "test_" + ("tenant" if scope[1] is None else "project") + "_extension",
                request.url.path,
                value,
                produce,
                validate_after_lock=lambda: self.fresh(db, session),
            )
        return result, work

    def checked_claim(self, db, scope, work):
        upload, head, claim = super().checked_claim(db, scope, work)
        if (
            claim["carrier_digest"] != head["carrier_digest"]
            or claim["carrier_digest"] != upload["intent"]["sha256"]
            or claim["artifact_size"] != upload["intent"]["size_bytes"]
            or claim["policy_revision"] != 1
            or claim["profile"] != PROFILE
            or claim["validated_revision"] + 1 != claim["revision"]
        ):
            fail(409)
        return upload, head, claim

    def dispatch(self, request, scope, work):
        """Recheck current authority after sealing, immediately before artifact I/O."""
        with self.authorized(request, scope, "test") as (db, session, _):
            upload, head, claim = self.checked_claim(db, scope, work)
            now = self.fresh(db, session)
            attempt = self.uploads.attempt(db, scope, upload["artifact_id"], work["worker"])
            if session["principal_id"] != claim["principal_id"]:
                fail(403)
            if (
                now >= claim["deadline"]
                or head["revision"] != claim["revision"]
                or self.record(db, head)["state"] != "testing"
                or attempt["purpose"] != "test"
                or attempt["deadline"] != claim["deadline"]
                or attempt["spool"] is None
            ):
                fail(409)
            self.retained(db, scope, head, upload)

    def terminal(self, db, scope, work, head, state, code, summary):
        previous = one(
            db,
            "SELECT * FROM aep.extension_qualification_observations WHERE tenant_id=%s AND worker=%s",
            (scope[0], work["worker"]),
        )
        if previous is not None:
            return previous
        if head["revision"] != work["revision"] or self.record(db, head)["state"] != "testing":
            fail(409)
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        successful = state == "ready_to_activate"
        evidence_id = identifier() if successful else None
        db.execute(
            "INSERT INTO aep.extension_qualification_observations "
            "(tenant_id,application_project_id,worker,observed_at,state,code,summary,evidence_id) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                *scope,
                work["worker"],
                now,
                state,
                code,
                Jsonb(summary) if summary is not None else None,
                evidence_id,
            ),
        )
        self.append(
            db,
            scope,
            head,
            {
                "state": state,
                "reason_code": code,
                "bundle_digest": summary["carrier_digest"] if successful else None,
                "evidence_ids": [evidence_id] if successful else [],
            },
            now,
        )
        return {"state": state, "code": code, "summary": summary, "evidence_id": evidence_id}

    def settle(self, request, scope, work, observation):
        try:
            return self._settle(request, scope, work, observation)
        except DatabaseError as error:
            # P5501 is emitted only by our elapsed-deadline success fences.
            # The failed authorized transaction has already unwound, so this
            # original owner can record failure without retrying success or I/O.
            # Transport errors and ambiguous COMMIT outcomes have no such proof.
            if error.sqlstate != "P5501":
                raise
            return self.settle_failure(scope, work)

    def _settle(self, request, scope, work, observation):
        with self.authorized(request, scope, "test") as (db, session, _):
            upload, head, claim = self.checked_claim(db, scope, work)
            now = self.fresh(db, session)
            if session["principal_id"] != claim["principal_id"]:
                fail(403)
            self.retained(db, scope, head, upload)
            attempt = self.uploads.attempt(db, scope, upload["artifact_id"], work["worker"])
            if (
                attempt["purpose"] != "test"
                or attempt["deadline"] != claim["deadline"]
                or attempt["spool"] is None
            ):
                fail(409)
            if (
                observation.local_quiescent is True
                and observation.code is None
                and now < claim["deadline"]
                and check_qualification_summary(
                    observation.summary, claim["manifest_digest"], claim["carrier_digest"]
                )
            ):
                predecessor = one(
                    db,
                    "SELECT summary FROM aep.extension_validation_observations "
                    "WHERE tenant_id=%s AND application_project_id IS NOT DISTINCT FROM %s "
                    "AND worker=%s AND state='validated'",
                    (*scope, claim["validation_worker"]),
                )
                if predecessor is None or any(
                    predecessor["summary"].get(name) != observation.summary[name]
                    for name in (
                        "manifest_digest",
                        "carrier_digest",
                        "inventory_digest",
                        "order_digest",
                        "file_count",
                        "skill_count",
                    )
                ):
                    return self.terminal(
                        db,
                        scope,
                        work,
                        head,
                        "deployment_failed",
                        "extension_custody_unavailable",
                        None,
                    )
                return self.terminal(
                    db,
                    scope,
                    work,
                    head,
                    "ready_to_activate",
                    "instruction_only_qualified",
                    observation.summary,
                )
            code = (
                observation.code
                if observation.local_quiescent is True
                and now < claim["deadline"]
                and type(observation.code) is str
                and observation.code in {"extension_invalid_package", "extension_secret"}
                else "extension_custody_unavailable"
            )
            return self.terminal(
                db,
                scope,
                work,
                head,
                "validation_failed"
                if code in {"extension_invalid_package", "extension_secret"}
                else "deployment_failed",
                code,
                None,
            )

    def evidence(self, request, scope, installation_id, evidence_id):
        with self.domain.session(request, scope[1], scope[0], content=True) as (db, session, _):
            if permission(scope, "read") not in permissions(session):
                fail(403)
            self.head(db, scope, installation_id)
            row = one(
                db,
                "SELECT c.*,o.summary,o.evidence_id,o.observed_at FROM aep.extension_qualification_claims c "
                "JOIN aep.extension_qualification_observations o USING(tenant_id,worker) "
                "WHERE c.tenant_id=%s AND c.application_project_id IS NOT DISTINCT FROM %s "
                "AND o.application_project_id IS NOT DISTINCT FROM c.application_project_id "
                "AND c.installation_id=%s AND o.evidence_id=%s AND o.state='ready_to_activate'",
                (*scope, installation_id, evidence_id),
            )
            if row is None:
                fail(404)
            summary = row["summary"]
            return {
                "evidence_id": row["evidence_id"],
                "tenant_id": scope[0],
                "application_project_id": scope[1],
                "installation_id": installation_id,
                "validated_revision": row["validated_revision"],
                "testing_revision": row["revision"],
                "qualified_revision": row["revision"] + 1,
                "package_digest": row["manifest_digest"],
                "bundle_digest": row["carrier_digest"],
                "inventory_digest": summary["inventory_digest"],
                "order_digest": summary["order_digest"],
                "file_count": summary["file_count"],
                "skill_count": summary["skill_count"],
                "policy_revision": row["policy_revision"],
                "profile": row["profile"],
                "scope": QUALIFICATION_SCOPE,
                "qualified_for_runtime": False,
                "checks": list(CHECKS),
                "not_applicable_checks": list(NOT_APPLICABLE),
                "created_at": row["observed_at"].isoformat(),
            }
