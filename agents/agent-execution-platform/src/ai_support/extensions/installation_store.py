"""Short installation transactions and shared original-worker custody ownership."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from urllib.parse import quote

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import fail, identifier
from ai_support.extensions.installation_types import MAX_REFERENCES, MAX_REVISION, SUCCESS_REASON
from ai_support.extensions.upload_store import UploadStore
from ai_support.pagination import Page

PAGE_BYTES = 1024 * 1024 - 2048


def one(db, statement, parameters):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(statement, parameters).fetchone()


def permission(scope, action):
    if scope[1] is None:
        return "tenant.tools.manage"
    return "project.tools." + (
        "read" if action == "read" else "manage" if action in {"disable", "remove"} else "install"
    )


def permissions(session):
    return set(session["governance_permissions"]) | set(
        (session["project_permissions"] or {}).get("permissions", [])
    )


def location(scope, installation_id):
    tenant, project = scope
    base = "/v1/tenants/" + quote(tenant, safe="")
    base += "/foundation" if project is None else "/projects/" + quote(project, safe="") + "/tools"
    return base + "/" + quote(installation_id, safe="")


class InstallationStore:
    purpose = "validate"
    claim_table = "extension_validation_claims"
    observation_table = "extension_validation_observations"

    def __init__(self, domain, origin, configuration):
        self.domain, self.origin = domain, origin
        self.uploads = UploadStore(domain, origin, configuration)

    @contextmanager
    def authorized(self, request, scope, action):
        with self.domain.session(
            request, scope[1], scope[0], content=True, authorization_write=True
        ) as (db, session, _):
            key = self.domain.mutation(request, session, permission(scope, action), self.origin)
            yield db, session, key

    def authorize(self, request, scope, action):
        with self.authorized(request, scope, action):
            pass

    @staticmethod
    def fresh(db, session):
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        if datetime.fromisoformat(session["expires_at"]) <= now:
            fail(401)
        return now

    @staticmethod
    def scope_row(db, scope, *, create=False, write=False):
        if create:
            db.execute(
                "INSERT INTO aep.extension_scope_heads(tenant_id,application_project_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                scope,
            )
        row = db.execute(
            "SELECT revision FROM aep.extension_scope_heads WHERE tenant_id=%s AND application_project_id IS NOT DISTINCT FROM %s"
            + (" FOR UPDATE" if write else " FOR SHARE"),
            scope,
        ).fetchone()
        return row[0] if row else 0

    @staticmethod
    def bump_scope(db, scope):
        row = db.execute(
            "UPDATE aep.extension_scope_heads SET revision=revision+1 WHERE tenant_id=%s AND application_project_id IS NOT DISTINCT FROM %s AND revision<%s RETURNING revision",
            (*scope, MAX_REVISION),
        ).fetchone()
        if row is None:
            fail(409)
        return row[0]

    @staticmethod
    def head(db, scope, installation_id, *, lock=False):
        row = one(
            db,
            "SELECT * FROM aep.extension_installation_heads WHERE tenant_id=%s AND application_project_id IS NOT DISTINCT FROM %s AND installation_id=%s"
            + (" FOR UPDATE" if lock else ""),
            (*scope, installation_id),
        )
        if row is None:
            fail(404)
        return row

    def locked(self, db, scope, installation_id):
        # The first read obtains immutable routing only, before any resource lock.
        initial = self.head(db, scope, installation_id)
        pool = self.uploads.pool(db)
        upload = self.uploads.row(db, scope, initial["artifact_id"])
        self.scope_row(db, scope, write=True)
        head = self.head(db, scope, installation_id, lock=True)
        return pool, upload, head

    @staticmethod
    def record(db, head):
        row = db.execute(
            "SELECT record FROM aep.extension_installation_revisions WHERE tenant_id=%s AND installation_id=%s AND revision=%s",
            (head["tenant_id"], head["installation_id"], head["revision"]),
        ).fetchone()
        if row is None:
            fail(503)
        return row[0]

    def append(self, db, scope, head, changes, now):
        if head["revision"] >= MAX_REVISION:
            fail(409)
        record = {
            **self.record(db, head),
            **changes,
            "revision": head["revision"] + 1,
            "scope_revision": self.bump_scope(db, scope),
            "updated_at": now.isoformat(),
        }
        self.domain.registry.validate("ExtensionInstallation", record)
        db.execute(
            "INSERT INTO aep.extension_installation_revisions VALUES (%s,%s,%s,%s,%s)",
            (*scope, head["installation_id"], record["revision"], Jsonb(record)),
        )
        db.execute(
            "UPDATE aep.extension_installation_heads SET revision=%s WHERE tenant_id=%s AND installation_id=%s",
            (record["revision"], scope[0], head["installation_id"]),
        )
        return record

    @staticmethod
    def retained(db, scope, head, upload):
        reference = db.execute(
            "SELECT artifact_id,artifact_version,released FROM aep.extension_installation_references WHERE tenant_id=%s AND application_project_id IS NOT DISTINCT FROM %s AND installation_id=%s",
            (*scope, head["installation_id"]),
        ).fetchone()
        if (
            reference != (head["artifact_id"], head["artifact_version"], False)
            or upload["version"] != head["artifact_version"]
            or upload["intent"]["sha256"] != head["carrier_digest"]
            or upload["receipt"] is None
            or not upload["charged"]
            or not upload["referenced"]
            or upload["gc_state"] != "retained"
        ):
            fail(409)

    def install(self, request, scope, value, manifest_bytes, manifest_digest):
        with self.authorized(request, scope, "install") as (db, session, key):

            def produce(_digest):
                self.uploads.pool(db)
                upload = self.uploads.row(db, scope, value["source"]["reference"])
                now = self.uploads.live(db, upload)
                if (
                    upload["receipt"] is None
                    or upload["intent"]["sha256"] != value["source"]["digest"]
                ):
                    fail(409)
                count = db.execute(
                    "SELECT count(*) FROM aep.extension_installation_references WHERE tenant_id=%s AND artifact_id=%s AND NOT released",
                    (scope[0], upload["artifact_id"]),
                ).fetchone()[0]
                if count >= MAX_REFERENCES:
                    fail(429)
                current = self.scope_row(db, scope, create=True, write=True)
                self.fresh(db, session)
                if current != value["expected_scope_revision"]:
                    fail(409)
                installation_id = identifier()
                manifest = value["external_manifest"]
                record = {
                    "installation_id": installation_id,
                    "tenant_id": scope[0],
                    "application_project_id": scope[1],
                    "scope": "tenant" if scope[1] is None else "project",
                    "kind": value["kind"],
                    "revision": 1,
                    "scope_revision": self.bump_scope(db, scope),
                    "state": "uploaded",
                    "package_digest": None,
                    "bundle_digest": None,
                    "policy_revision": 1,
                    "source": value["source"],
                    "access": value["access"],
                    "mandatory": scope[1] is None,
                    "evidence_ids": [],
                    "reason_code": None,
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                    "display_name": manifest["name"],
                    "version": manifest["version"],
                    "component_ids": [],
                }
                self.domain.registry.validate("ExtensionInstallation", record)
                if len(canonical_json(record)) > PAGE_BYTES:
                    fail(413)
                db.execute(
                    "INSERT INTO aep.extension_installation_heads (tenant_id,application_project_id,installation_id,artifact_id,artifact_version,manifest_bytes,manifest_digest,carrier_digest,principal_id,created_at,revision,page_key) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1,%s)",
                    (
                        *scope,
                        installation_id,
                        upload["artifact_id"],
                        upload["version"],
                        manifest_bytes,
                        manifest_digest,
                        upload["intent"]["sha256"],
                        session["principal_id"],
                        now,
                        installation_id.encode(),
                    ),
                )
                db.execute(
                    "INSERT INTO aep.extension_installation_revisions VALUES (%s,%s,%s,1,%s)",
                    (*scope, installation_id, Jsonb(record)),
                )
                db.execute(
                    "INSERT INTO aep.extension_installation_references (tenant_id,application_project_id,installation_id,artifact_id,artifact_version) VALUES (%s,%s,%s,%s,%s)",
                    (*scope, installation_id, upload["artifact_id"], upload["version"]),
                )
                return 201, record, location(scope, installation_id)

            result = self.domain.admitted(
                db,
                session,
                key,
                "install_" + ("tenant" if scope[1] is None else "project") + "_extension",
                request.url.path,
                value,
                produce,
                validate_after_lock=lambda: self.fresh(db, session),
            )
        return result

    def admit_validation(self, request, scope, installation_id, value, worker):
        work = None
        with self.authorized(request, scope, "validate") as (db, session, key):

            def produce(_digest):
                nonlocal work
                pool, upload, head = self.locked(db, scope, installation_id)
                now = self.fresh(db, session)
                record = self.record(db, head)
                if head["revision"] != value["expected_revision"] or record["state"] not in {
                    "uploaded",
                    "validation_failed",
                    "policy_denied",
                    "deployment_failed",
                }:
                    fail(409)
                self.retained(db, scope, head, upload)
                claim = self.uploads.claim(db, pool, scope, upload, "validate", now, worker)
                admitted = self.append(
                    db,
                    scope,
                    head,
                    {
                        "state": "validating",
                        "reason_code": None,
                        "bundle_digest": None,
                        "evidence_ids": [],
                    },
                    now,
                )
                db.execute(
                    "INSERT INTO aep.extension_validation_claims VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        *scope,
                        worker,
                        installation_id,
                        admitted["revision"],
                        upload["artifact_id"],
                        upload["version"],
                        head["manifest_digest"],
                        session["principal_id"],
                        now,
                        claim["deadline"],
                    ),
                )
                work = {
                    **claim,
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
                "validate_" + ("tenant" if scope[1] is None else "project") + "_extension",
                request.url.path,
                value,
                produce,
                validate_after_lock=lambda: self.fresh(db, session),
            )
        return result, work

    def observed_admission(self, request, scope, installation_id, value, worker):
        """Reconcile this owner's ambiguous admission; never adopt another worker."""
        with self.authorized(request, scope, self.purpose) as (db, session, key):
            _, previous = self.domain.lookup_admission(
                db,
                session,
                key,
                self.purpose + "_" + ("tenant" if scope[1] is None else "project") + "_extension",
                request.url.path,
                value,
                validate_after_lock=lambda: self.fresh(db, session),
            )
            if previous is None:
                return None
            pool, upload, head = self.locked(db, scope, installation_id)
            del pool
            claim = one(
                db,
                f"SELECT * FROM aep.{self.claim_table} WHERE tenant_id=%s AND application_project_id IS NOT DISTINCT FROM %s AND worker=%s",
                (*scope, worker),
            )
            if claim is None:
                # A historical receipt belongs to a different owner; no dispatch.
                return previous, None
            if (
                claim["installation_id"] != installation_id
                or claim["principal_id"] != session["principal_id"]
                or claim["revision"] != previous[1]["revision"]
            ):
                fail(409)
            attempt = self.uploads.attempt(db, scope, upload["artifact_id"], worker)
            if head["revision"] != claim["revision"] or attempt["spool"] is not None:
                return previous, None
            self.retained(db, scope, head, upload)
            return previous, {
                "row": upload,
                "worker": worker,
                "deadline": claim["deadline"],
                "purpose": self.purpose,
                "installation_id": installation_id,
                "revision": claim["revision"],
                "manifest_bytes": bytes(head["manifest_bytes"]),
                "manifest_digest": head["manifest_digest"],
                "principal_id": claim["principal_id"],
            }

    def checked_claim(self, db, scope, work):
        _, upload, head = self.locked(db, scope, work["installation_id"])
        claim = one(
            db,
            f"SELECT * FROM aep.{self.claim_table} WHERE tenant_id=%s AND application_project_id IS NOT DISTINCT FROM %s AND worker=%s FOR UPDATE",
            (*scope, work["worker"]),
        )
        if (
            claim is None
            or any(
                claim[k] != work[k]
                for k in (
                    "installation_id",
                    "revision",
                    "manifest_digest",
                    "principal_id",
                    "deadline",
                )
            )
            or claim["artifact_id"] != work["row"]["artifact_id"]
            or claim["artifact_version"] != work["row"]["version"]
        ):
            fail(409)
        return upload, head, claim

    def spooled(self, request, scope, work, binding):
        with self.authorized(request, scope, self.purpose) as (db, session, _):
            upload, head, claim = self.checked_claim(db, scope, work)
            now = self.fresh(db, session)
            if (
                claim["principal_id"] != session["principal_id"]
                or now >= claim["deadline"]
                or head["revision"] != claim["revision"]
            ):
                fail(409)
            self.retained(db, scope, head, upload)
            self.uploads.attempt(db, scope, upload["artifact_id"], work["worker"])
            db.execute(
                "UPDATE aep.extension_upload_attempts SET spool=%s WHERE tenant_id=%s AND worker=%s",
                (Jsonb(binding), scope[0], work["worker"]),
            )

    @contextmanager
    def owned(self, scope, work):
        # This physical/failure path cannot consume new input or publish success.
        with (
            self.domain.pool.connection() as db,
            tenant_transaction(
                db,
                tenant_id=scope[0],
                principal_id=work["principal_id"],
                application_project_id=scope[1],
            ),
        ):
            # INSERT foreign keys also lock this row. Take that lock before the
            # shared pool so current-authority writers cannot invert the order.
            if (
                db.execute(
                    "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR KEY SHARE",
                    (scope[0],),
                ).fetchone()
                is None
            ):
                fail(409)
            upload, head, claim = self.checked_claim(db, scope, work)
            yield db, upload, head, claim

    def terminal(self, db, scope, work, head, state, code, summary):
        previous = one(
            db,
            "SELECT * FROM aep.extension_validation_observations WHERE tenant_id=%s AND worker=%s",
            (scope[0], work["worker"]),
        )
        if previous is not None:
            return previous
        if head["revision"] != work["revision"] or self.record(db, head)["state"] != "validating":
            fail(409)
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        changes = {"state": state, "reason_code": code}
        if state == "validated":
            manifest = strict_json(bytes(head["manifest_bytes"]), max_bytes=1024 * 1024)
            changes.update(
                package_digest=head["manifest_digest"],
                component_ids=sorted(row["skill_id"] for row in manifest["components"]),
            )
        db.execute(
            "INSERT INTO aep.extension_validation_observations VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (
                *scope,
                work["worker"],
                now,
                state,
                code,
                Jsonb(summary) if summary is not None else None,
            ),
        )
        self.append(db, scope, head, changes, now)
        return {"state": state, "code": code, "summary": summary}

    def settle(self, request, scope, work, observation):
        with self.authorized(request, scope, "validate") as (db, session, _):
            upload, head, claim = self.checked_claim(db, scope, work)
            now = self.fresh(db, session)
            if session["principal_id"] != claim["principal_id"]:
                fail(403)
            self.retained(db, scope, head, upload)
            if (
                observation.summary is not None
                and observation.local_quiescent
                and now < claim["deadline"]
            ):
                return self.terminal(
                    db, scope, work, head, "validated", SUCCESS_REASON, observation.summary
                )
            code = (
                observation.code
                if observation.local_quiescent and now < claim["deadline"]
                else "extension_custody_unavailable"
            )
            state = (
                "validation_failed"
                if code in {"extension_invalid_package", "extension_secret"}
                else "deployment_failed"
            )
            return self.terminal(
                db, scope, work, head, state, code or "extension_custody_unavailable", None
            )

    def settle_failure(self, scope, work, *, denied=False):
        with self.owned(scope, work) as (db, _, head, _):
            return self.terminal(
                db,
                scope,
                work,
                head,
                "policy_denied" if denied else "deployment_failed",
                "extension_permission_denied" if denied else "extension_custody_unavailable",
                None,
            )

    def observed_terminal(self, scope, work):
        with self.owned(scope, work) as (db, _, _, _):
            return one(
                db,
                f"SELECT * FROM aep.{self.observation_table} WHERE tenant_id=%s AND worker=%s",
                (scope[0], work["worker"]),
            )

    def release(self, scope, work, *, cleaned, quiescent):
        if not cleaned or not quiescent:
            return False
        with self.owned(scope, work) as (db, _, _, _):
            observed = db.execute(
                f"SELECT 1 FROM aep.{self.observation_table} WHERE tenant_id=%s AND worker=%s",
                (scope[0], work["worker"]),
            ).fetchone()
            if observed is None:
                return False
            attempt = one(
                db,
                "SELECT * FROM aep.extension_upload_attempts WHERE tenant_id=%s AND worker=%s FOR UPDATE",
                (scope[0], work["worker"]),
            )
            if (
                attempt is None
                or attempt["purpose"] != self.purpose
                or attempt["artifact_id"] != work["row"]["artifact_id"]
            ):
                fail(409)
            if not attempt["released"]:
                db.execute(
                    "UPDATE aep.extension_upload_attempts SET released=true WHERE tenant_id=%s AND worker=%s",
                    (scope[0], work["worker"]),
                )
            return True

    def observed_release(self, scope, work):
        """Observe only the original released attempt after a lost COMMIT reply."""
        with self.owned(scope, work) as (db, _, _, _):
            row = db.execute(
                "SELECT released FROM aep.extension_upload_attempts WHERE tenant_id=%s "
                "AND worker=%s AND artifact_id=%s AND purpose=%s",
                (scope[0], work["worker"], work["row"]["artifact_id"], self.purpose),
            ).fetchone()
            return row is not None and row[0] is True

    def lifecycle(self, request, scope, installation_id, action, value):
        with self.authorized(request, scope, action) as (db, session, key):

            def produce(_digest):
                _, upload, head = self.locked(db, scope, installation_id)
                now = self.fresh(db, session)
                current = self.record(db, head)
                if (
                    head["revision"] != value["expected_revision"]
                    or current["state"] in {"validating", "testing", "removed"}
                    or (action == "disable" and current["state"] == "disabled")
                ):
                    fail(409)
                if db.execute(
                    "SELECT 1 FROM aep.extension_upload_attempts WHERE tenant_id=%s AND artifact_id=%s AND NOT released",
                    (scope[0], upload["artifact_id"]),
                ).fetchone():
                    fail(409)
                record = self.append(
                    db,
                    scope,
                    head,
                    {
                        "state": "disabled" if action == "disable" else "removed",
                        "reason_code": None,
                    },
                    now,
                )
                if action == "remove":
                    db.execute(
                        "UPDATE aep.extension_installation_references SET released=true WHERE tenant_id=%s AND installation_id=%s",
                        (scope[0], installation_id),
                    )
                return 202, record, location(scope, installation_id)

            result = self.domain.admitted(
                db,
                session,
                key,
                action + "_" + ("tenant" if scope[1] is None else "project") + "_extension",
                request.url.path,
                value,
                produce,
                validate_after_lock=lambda: self.fresh(db, session),
            )
        return result

    def read(self, request, scope, installation_id=None, *, scope_only=False):
        with self.domain.session(request, scope[1], scope[0], content=True) as (
            db,
            session,
            visible,
        ):
            needed = {permission(scope, "read")}
            if scope_only:
                needed |= {permission(scope, "install"), permission(scope, "remove")}
            if not (permissions(session) & needed):
                fail(403)
            scope_revision = self.scope_row(db, scope)
            if scope_only:
                return {
                    "tenant_id": scope[0],
                    "application_project_id": scope[1],
                    "scope_revision": scope_revision,
                }
            if installation_id is not None:
                return self.record(db, self.head(db, scope, installation_id))
            page = Page(
                request,
                self.domain.secret,
                session,
                visible,
                "extension-installations:" + str(scope_revision),
                scope[1],
            )
            rows, used = [], 0
            with db.cursor(name="extension_installation_page") as cursor:
                cursor.itersize = 1
                cursor.execute(
                    "SELECT h.page_key,r.record FROM aep.extension_installation_heads h JOIN aep.extension_installation_revisions r USING(tenant_id,installation_id,revision) WHERE h.tenant_id=%s AND h.application_project_id IS NOT DISTINCT FROM %s AND h.page_key>%s ORDER BY h.page_key LIMIT %s",
                    (*scope, page.after, page.limit + 1),
                )
                for key, record in cursor:
                    size = len(canonical_json(record)) + 1
                    if rows and used + size > PAGE_BYTES:
                        page.limit = len(rows)
                        rows.append((b"", record))
                        break
                    rows.append((key, record))
                    used += size
            return {**page.response(rows), "scope_revision": scope_revision}
