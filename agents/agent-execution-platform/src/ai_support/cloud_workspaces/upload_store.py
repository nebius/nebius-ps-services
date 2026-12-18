"""Workspace-owned upload metadata and atomic manifest publication.

Every method operates in a caller-owned short transaction. This module performs
no client, filesystem, object-store or scanner I/O.
"""

from __future__ import annotations

import copy
import hashlib
import re
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from psycopg.types.json import Jsonb

from ai_support.cloud_workspaces.service import fresh
from ai_support.cloud_workspaces.upload_manifest import checked_manifest
from ai_support.cloud_workspaces.upload_types import (
    ADMISSION_SECONDS,
    CLASSIFICATION,
    MAX_OUTSTANDING_UPLOADS,
    MAX_RETAINED_REVISIONS,
    MAX_UPLOAD_BYTES,
    MEDIA_TYPES,
    PROFILE_DIGEST,
    ScanIntent,
    ScanObservation,
    VerifiedCustody,
    WriteIntent,
    valid_provider_version,
)
from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import fail, identifier

SCOPE_SQL = "tenant_id=%s AND application_project_id=%s AND cloud_workspace_id=%s"
UPLOAD_COLUMNS = (
    "upload_id,principal_id,artifact_id,file_id,object_version,record,intent,custody,"
    "scan_intent,scan_handle,scan_observation,created_at,expires_at,expected_bytes,"
    "put_state,scan_state,writer_quiescent,scan_quiescent,gc_state,committed,charge_state"
)


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def identity(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 512 or "\x00" in value:
        fail(422)
    return value


def validate_admission(value):
    if (
        type(value["bytes"]) is not int
        or not 1 <= value["bytes"] <= MAX_UPLOAD_BYTES
        or value["media_type"] not in MEDIA_TYPES
        or not value["display_name"].strip()
        or any(ord(c) < 32 or ord(c) == 127 for c in value["display_name"])
        or len(value["sha256"]) != 64
    ):
        fail(422)


class UploadStore:
    def __init__(self, db, domain, session, project, workspace):
        self.db, self.domain, self.session = db, domain, session
        self.scope = session["tenant_id"], project, identity(workspace)
        self.person = session["principal_id"]
        self.publication_expiry = None
        self.admission_expiry = None

    def admission_fresh(self):
        if self.admission_expiry is not None and self.admission_expiry <= datetime.now(UTC):
            fail(410)

    def publication_fresh(self):
        if self.publication_expiry is not None and self.publication_expiry <= datetime.now(UTC):
            fail(410)

    def authorize(self, permission):
        fresh(self.session)
        project = self.session["project_permissions"]
        if not project or permission not in project["permissions"]:
            fail(403)

    def workspace(self, *, lock=False):
        row = self.db.execute(
            "SELECT record FROM aep.cloud_workspaces WHERE "
            + SCOPE_SQL
            + (" FOR UPDATE" if lock else ""),
            self.scope,
        ).fetchone()
        if row is None or row[0]["owner_principal_id"] != self.person:
            fail(404)
        if row[0]["state"] != "active" or row[0]["visibility"] != "private":
            fail(409)
        return row[0]

    def location(self, suffix):
        tenant, project, workspace = (quote(v, safe="") for v in self.scope)
        return f"/v1/tenants/{tenant}/projects/{project}/workspaces/{workspace}/" + suffix

    def quota(self, limit):
        self.db.execute(
            "INSERT INTO aep.workspace_upload_quota(tenant_id,application_project_id,cloud_workspace_id,limit_bytes) "
            "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (*self.scope, limit),
        )
        row = self.db.execute(
            "SELECT limit_bytes,reserved_bytes,retained_bytes,manifest_bytes,revision_count "
            "FROM aep.workspace_upload_quota WHERE " + SCOPE_SQL + " FOR UPDATE",
            self.scope,
        ).fetchone()
        # A new startup quota cannot hide retained/reserved accounting.
        if row[0] != limit:
            fail(503)
        return row

    def upload(self, upload_id, *, lock=False):
        row = self.db.execute(
            "SELECT "
            + UPLOAD_COLUMNS
            + " FROM aep.workspace_uploads WHERE "
            + SCOPE_SQL
            + " AND upload_id=%s"
            + (" FOR UPDATE" if lock else ""),
            (*self.scope, identity(upload_id)),
        ).fetchone()
        if row is None or row[1] != self.person:
            fail(404)
        return dict(zip(UPLOAD_COLUMNS.split(","), row, strict=True))

    def admission(self, row):
        value = copy.deepcopy(row["record"])
        # GET projects expiry without changing the durable state or custody.
        if not row["committed"] and row["expires_at"] <= datetime.now(UTC):
            value.update(
                state="expired",
                file_id=None,
                ready_artifact=None,
                blocking_codes=["upload_expired"],
            )
        elif value["state"] == "ready":
            self.checked_artifact(row)
        return value

    def live(self, row):
        self.admission_expiry = row["expires_at"]
        if row["expires_at"] <= datetime.now(UTC):
            fail(410)
        if row["gc_state"] != "retained":
            fail(409)

    def audit(self, operation, resource, revision=0):
        event = {
            "event_id": identifier(),
            "tenant_id": self.scope[0],
            "actor_id": self.person,
            "operation": operation,
            "outcome": "succeeded",
            "resource_id": resource,
            "revision": revision,
            "occurred_at": datetime.now(UTC).isoformat(),
            "changed_permissions": [],
        }
        self.domain.registry.validate("AccessAuditEvent", event)
        metadata = {"application_project_id": self.scope[1]}
        self.db.execute(
            "INSERT INTO aep.access_audit VALUES (%s,%s,%s,%s,%s)",
            (self.scope[0], self.scope[1], event["event_id"], Jsonb(event), Jsonb(metadata)),
        )
        self.db.execute(
            "INSERT INTO aep.access_outbox VALUES (%s,%s,%s,%s)",
            (self.scope[0], self.scope[1], event["event_id"], Jsonb({**event, **metadata})),
        )

    def _write_intent(
        self, value, upload_id, artifact_id, storage_binding_id, object_id, operation_id
    ):
        intent_fields = {
            "storage_binding_id": storage_binding_id,
            "object_id": object_id,
            "operation_id": operation_id,
            "expected_sha256": value["sha256"],
            "expected_bytes": value["bytes"],
            "media_type": value["media_type"],
        }
        return WriteIntent(
            **intent_fields,
            intent_digest=digest(
                {
                    "scope": self.scope,
                    "principal": self.person,
                    "upload_id": upload_id,
                    "artifact_id": artifact_id,
                    **intent_fields,
                }
            ),
        )

    def admit(self, value, *, quota_limit, storage_binding_id):
        validate_admission(value)
        quota = self.quota(quota_limit)
        count = self.db.execute(
            "SELECT count(*) FROM aep.workspace_uploads WHERE "
            + SCOPE_SQL
            + " AND NOT committed AND charge_state!='released'",
            self.scope,
        ).fetchone()[0]
        if count >= MAX_OUTSTANDING_UPLOADS or sum(quota[1:4]) + value["bytes"] > quota[0]:
            fail(409)
        upload_id, artifact_id, object_version = identifier(), identifier(), identifier()
        now = datetime.now(UTC)
        intent = self._write_intent(
            value, upload_id, artifact_id, storage_binding_id, identifier(), identifier()
        )
        record = {
            "tenant_id": self.scope[0],
            "application_project_id": self.scope[1],
            "cloud_workspace_id": self.scope[2],
            "upload_id": upload_id,
            "state": "staged",
            "expires_at": (now + timedelta(seconds=ADMISSION_SECONDS)).isoformat(),
            "staging_artifact_id": artifact_id,
            "file_id": None,
            "ready_artifact": None,
            "blocking_codes": [],
            "admitted_request": copy.deepcopy(value),
            "admitted_request_digest": digest(value),
            "initiating_principal_id": self.person,
        }
        self.domain.registry.validate("UploadAdmission", record)
        self.db.execute(
            "INSERT INTO aep.workspace_uploads(tenant_id,application_project_id,cloud_workspace_id,upload_id,"
            "principal_id,artifact_id,object_version,record,intent,created_at,expires_at,expected_bytes) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                *self.scope,
                upload_id,
                self.person,
                artifact_id,
                object_version,
                Jsonb(record),
                Jsonb(asdict(intent)),
                now,
                datetime.fromisoformat(record["expires_at"]),
                value["bytes"],
            ),
        )
        self.db.execute(
            "UPDATE aep.workspace_upload_quota SET reserved_bytes=reserved_bytes+%s WHERE "
            + SCOPE_SQL,
            (value["bytes"], *self.scope),
        )
        self.audit("admit_workspace_upload", upload_id)
        return 201, record, self.location("uploads/" + upload_id)

    def sources(self, file_ids, *, publishing=False):
        sources = {}
        selected = [identity(file_id) for file_id in sorted(set(file_ids))]
        rows = self.db.execute(
            "SELECT "
            + UPLOAD_COLUMNS
            + " FROM aep.workspace_uploads WHERE "
            + SCOPE_SQL
            + " AND file_id=ANY(%s) ORDER BY file_id"
            + (" FOR UPDATE" if publishing else ""),
            (*self.scope, selected),
        ).fetchall()
        if len(rows) != len(selected):
            fail(404)
        for row in rows:
            value = dict(zip(UPLOAD_COLUMNS.split(","), row, strict=True))
            if (
                value["principal_id"] != self.person
                or value["record"]["state"] != "ready"
                or value["custody"] is None
                or value["scan_state"] != "cleaned"
                or value["scan_quiescent"] is not True
            ):
                fail(404)
            if value["gc_state"] != "retained":
                fail(409)
            if not value["committed"]:
                if not publishing:
                    fail(404)
                self.live(value)
            self.checked_artifact(value)
            sources[value["file_id"]] = value
        return sources

    def checked_artifact(self, row):
        """Readiness never substitutes for exact server-owned custody equality."""
        try:
            return self._validate_original(row)
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            fail(409)

    def _validate_original(self, row):
        record, held, intent = row["record"], row["custody"], row["intent"]
        declared = record["admitted_request"]
        original = self._write_intent(
            declared,
            row["upload_id"],
            row["artifact_id"],
            intent["storage_binding_id"],
            intent["object_id"],
            intent["operation_id"],
        )
        if (
            (record["tenant_id"], record["application_project_id"], record["cloud_workspace_id"])
            != self.scope
            or row["principal_id"] != self.person
            or record["initiating_principal_id"] != self.person
            or record["upload_id"] != row["upload_id"]
            or record["staging_artifact_id"] != row["artifact_id"]
            or record["state"] != "ready"
            or record["blocking_codes"] != []
            or not isinstance(row["file_id"], str)
            or not row["file_id"]
            or type(declared["bytes"]) is not int
            or type(row["expected_bytes"]) is not int
            or row["expected_bytes"] != declared["bytes"]
            or type(intent["expected_bytes"]) is not int
            or intent != asdict(original)
            or row["put_state"] != "verified"
            or row["gc_state"] != "retained"
        ):
            fail(409)
        expected = {
            "artifact_id": row["artifact_id"],
            "tenant_id": self.scope[0],
            "application_project_id": self.scope[1],
            "object_version": row["object_version"],
            "sha256": declared["sha256"],
            "bytes": declared["bytes"],
            "media_type": declared["media_type"],
            "classification": CLASSIFICATION,
            "lineage_id": "original-upload-" + row["upload_id"],
        }
        verified = VerifiedCustody.from_record(held)
        if (
            type(record["ready_artifact"]["bytes"]) is not int
            or record["ready_artifact"] != expected
            or row["record"]["file_id"] != row["file_id"]
            or row["record"]["admitted_request_digest"] != digest(declared)
            or verified.sha256 != original.expected_sha256
            or type(verified.bytes) is not int
            or verified.bytes != original.expected_bytes
            or verified.media_type != original.media_type
            or verified.intent_digest != original.intent_digest
            or verified.operation_id != original.operation_id
            or verified.version.storage_binding_id != original.storage_binding_id
            or verified.version.object_id != original.object_id
            or not valid_provider_version(verified.version.provider_version_id)
        ):
            fail(409)
        self._validate_accepted_scan(row, held)
        self.domain.registry.validate("Artifact", expected)
        return expected

    def _validate_accepted_scan(self, row, held):
        """Rejoin the retained verdict to these exact bytes and object version."""
        scan = ScanIntent.from_record(row["scan_intent"])
        observed = ScanObservation(**row["scan_observation"])
        handle = row["scan_handle"]
        source = digest({"scope": self.scope, "upload_id": row["upload_id"], "custody": held})
        if (
            row["scan_state"] != "cleaned"
            or row["scan_quiescent"] is not True
            or not all(
                isinstance(v, str) and v
                for v in (
                    scan.scan_id,
                    scan.engine_binding_id,
                    observed.engine_identity,
                    observed.runtime_identity,
                )
            )
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", scan.image_digest)
            or scan.deadline > row["expires_at"]
            or scan.custody_identity != digest(held)
            or scan.input_binding_digest != source
            or scan.expected_sha256 != held["sha256"]
            or type(scan.expected_bytes) is not int
            or scan.expected_bytes != held["bytes"]
            or scan.media_type != held["media_type"]
            or scan.policy_digest != PROFILE_DIGEST
            or scan.scanner_profile_digest != PROFILE_DIGEST
            or observed.scan_id != scan.scan_id
            or observed.input_binding_digest != source
            or observed.policy_digest != scan.policy_digest
            or observed.scanner_profile_digest != scan.scanner_profile_digest
            or observed.phase != "exited"
            or observed.verdict != "accepted"
            or observed.blocking_code is not None
            or observed.quiescent is not True
            or observed.actual_sha256 != held["sha256"]
            or type(observed.actual_bytes) is not int
            or observed.actual_bytes != held["bytes"]
            or (
                handle is not None
                and handle
                != {
                    "scan_id": scan.scan_id,
                    "runtime_identity": observed.runtime_identity,
                    "engine_identity": observed.engine_identity,
                }
            )
        ):
            fail(409)

    def publish(self, value, *, quota_limit):
        head = self.workspace(lock=True)
        quota = self.quota(quota_limit)
        if head["head_revision_id"] != value["expected_head_revision_id"]:
            fail(409)
        if quota[4] >= MAX_RETAINED_REVISIONS:
            fail(409)
        manifest = value["manifest"]
        sources = self.sources((e["file_id"] for e in manifest["entries"]), publishing=True)
        self.publication_expiry = min(
            (row["expires_at"] for row in sources.values() if not row["committed"]), default=None
        )
        trusted = {file_id: row["record"]["ready_artifact"] for file_id, row in sources.items()}
        content, sha = checked_manifest(manifest, trusted)
        if sum(quota[1:4]) + len(content) > quota[0]:
            fail(409)
        revision, artifact, now = identifier(), identifier(), datetime.now(UTC)
        self.db.execute(
            "INSERT INTO aep.workspace_revisions VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (*self.scope, revision, head["head_revision_id"], artifact, sha, content, now),
        )
        with self.db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO aep.workspace_revision_files VALUES (%s,%s,%s,%s,%s,%s,%s)",
                [
                    (
                        *self.scope,
                        revision,
                        entry["file_id"],
                        entry["logical_path"],
                        entry["artifact_id"],
                    )
                    for entry in manifest["entries"]
                ],
            )
        charged = 0
        for row in sources.values():
            if not row["committed"]:
                charged += row["expected_bytes"]
                self.db.execute(
                    "UPDATE aep.workspace_uploads SET committed=true,charge_state='retained' WHERE "
                    + SCOPE_SQL
                    + " AND upload_id=%s",
                    (*self.scope, row["upload_id"]),
                )
        self.db.execute(
            "UPDATE aep.workspace_upload_quota SET reserved_bytes=reserved_bytes-%s,retained_bytes=retained_bytes+%s,"
            "manifest_bytes=manifest_bytes+%s,revision_count=revision_count+1 WHERE " + SCOPE_SQL,
            (charged, charged, len(content), *self.scope),
        )
        self.db.execute(
            "UPDATE aep.cloud_workspaces SET head_revision_id=%s,record=jsonb_set(record,'{head_revision_id}',to_jsonb(%s::text)) WHERE "
            + SCOPE_SQL,
            (revision, revision, *self.scope),
        )
        self.audit("create_workspace_revision", revision, quota[4] + 1)
        result = 201, self.revision(revision), self.location("revisions/" + revision)
        self.publication_fresh()
        return result

    def revision(self, revision_id):
        row = self.db.execute(
            "SELECT parent_revision_id,manifest_artifact_id,manifest_digest,manifest_content,created_at "
            "FROM aep.workspace_revisions WHERE " + SCOPE_SQL + " AND revision_id=%s",
            (*self.scope, identity(revision_id)),
        ).fetchone()
        if row is None:
            fail(404)
        manifest = strict_json(bytes(row[3]), max_bytes=4 * 1024 * 1024)
        sources = self.sources(e["file_id"] for e in manifest["entries"])
        content, sha = checked_manifest(
            manifest,
            {file_id: value["record"]["ready_artifact"] for file_id, value in sources.items()},
        )
        if content != bytes(row[3]) or sha != row[2]:
            fail(409)
        return {
            "tenant_id": self.scope[0],
            "application_project_id": self.scope[1],
            "cloud_workspace_id": self.scope[2],
            "revision_id": revision_id,
            "parent_revision_id": row[0],
            "manifest_artifact_id": row[1],
            "manifest_digest": row[2],
            "created_at": row[4].isoformat(),
            "manifest": manifest,
        }

    def files(self, revision_id):
        if revision_id is None:
            return []
        revision = self.revision(revision_id)
        sources = self.sources(e["file_id"] for e in revision["manifest"]["entries"])
        return [
            {
                "file_id": entry["file_id"],
                "artifact_id": entry["artifact_id"],
                "sha256": entry["sha256"],
                "bytes": entry["bytes"],
                "lineage_id": entry["lineage_id"],
                "logical_path": entry["logical_path"],
                "display_name": sources[entry["file_id"]]["record"]["admitted_request"][
                    "display_name"
                ],
                "media_type": sources[entry["file_id"]]["record"]["admitted_request"]["media_type"],
            }
            for entry in sorted(revision["manifest"]["entries"], key=lambda e: e["logical_path"])
        ]
