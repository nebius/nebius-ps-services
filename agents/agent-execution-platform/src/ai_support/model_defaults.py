"""Current-authorized project defaults: immutable authored intent, never activation."""

import hashlib
import json
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import fail
from ai_support.model_defaults_records import (
    BODY_LIMIT,
    MAX_REVISION,
    PURPOSES,
    ModelReference,
    validate_update,
)


class ModelDefaults:
    def __init__(self, db, domain, authority, refresh):
        self.db, self.domain, self.authority, self.refresh = db, domain, authority, refresh
        self.tenant = authority.current_session.tenant_id
        self.project = authority.application_project_id

    def current(self, permission):
        authority = self.refresh()
        if permission not in authority.project_permissions:
            fail(403)
        self.authority = authority
        return authority

    def location(self):
        return (
            f"/v1/tenants/{quote(self.tenant, safe='')}/projects/"
            f"{quote(self.project, safe='')}/agent-defaults"
        )

    def get(self):
        self.current("project.models.read")
        row = self.db.execute(
            "SELECT r.record_bytes,r.record_sha256 FROM aep.project_agent_default_heads h "
            "JOIN aep.project_agent_default_revisions r "
            "USING (tenant_id,application_project_id,revision) "
            "WHERE h.tenant_id=%s AND h.application_project_id=%s",
            (self.tenant, self.project),
        ).fetchone()
        if row is None:
            fail(404)
        raw = bytes(row[0])
        if hashlib.sha256(raw).hexdigest() != row[1]:
            raise ValueError("model_defaults_storage")
        value = strict_json(raw)
        self.domain.registry.validate("ProjectAgentDefaults", value)
        if canonical_json(value) != raw:
            raise ValueError("model_defaults_storage")
        self.current("project.models.read")
        return value

    def original_result(self, result):
        """Bind replay to its immutable revision, independently of today's head."""
        status, record, location, expires = result
        if (
            status != 200
            or location != self.location()
            or record.get("tenant_id") != self.tenant
            or record.get("application_project_id") != self.project
            or type(record.get("revision")) is not int
        ):
            raise ValueError("model_defaults_receipt")
        row = self.db.execute(
            "SELECT record_bytes,record_sha256 FROM aep.project_agent_default_revisions "
            "WHERE tenant_id=%s AND application_project_id=%s AND revision=%s",
            (self.tenant, self.project, record["revision"]),
        ).fetchone()
        if row is None:
            raise ValueError("model_defaults_receipt")
        raw = bytes(row[0])
        if hashlib.sha256(raw).hexdigest() != row[1] or canonical_json(record) != raw:
            raise ValueError("model_defaults_receipt")
        # JSONB receipt storage may reorder fields. Decode the original canonical
        # bytes for identical initial/replayed transport rendering.
        original = strict_json(raw)
        self.domain.registry.validate("ProjectAgentDefaults", original)
        return status, original, location, expires

    def model_references(self, defaults):
        # Complete discovery precedes the first model-head lock. Every distinct
        # head is locked in UTF-8 order; revision data is read only after waits.
        identities = sorted(
            {item["configuration_id"] for item in defaults.values() if item is not None},
            key=lambda item: item.encode("utf-8"),
        )
        for identity in identities:
            row = self.db.execute(
                "SELECT configuration_id FROM aep.project_model_configurations "
                "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s "
                "FOR SHARE",
                (self.tenant, self.project, identity),
            ).fetchone()
            if row is None:
                fail(404)
        self.current("project.models.manage")
        originals = {}
        for identity in identities:
            row = self.db.execute(
                "SELECT h.revision,h.state,r.candidate_digest,r.settings->>'purpose' "
                "FROM aep.project_model_configurations h JOIN aep.project_model_revisions r "
                "USING (tenant_id,application_project_id,configuration_id,revision) "
                "WHERE h.tenant_id=%s AND h.application_project_id=%s AND h.configuration_id=%s",
                (self.tenant, self.project, identity),
            ).fetchone()
            if row is None:
                fail(404)
            if row[1] != "draft":
                fail(409)
            originals[identity] = (ModelReference(identity, row[0], row[2]), row[3])
        references = {}
        for purpose, selection in defaults.items():
            if selection is None:
                references[purpose] = None
            else:
                original, authored_purpose = originals[selection["configuration_id"]]
                if authored_purpose != purpose:
                    fail(404)
                references[purpose] = original
        return references

    def save(self, value, request_digest):
        self.db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            (json.dumps(("aep.project-agent-defaults.v1", self.tenant, self.project)),),
        )
        head = self.db.execute(
            "SELECT revision FROM aep.project_agent_default_heads "
            "WHERE tenant_id=%s AND application_project_id=%s FOR UPDATE",
            (self.tenant, self.project),
        ).fetchone()
        self.current("project.models.manage")
        expected = 0 if head is None else head[0]
        if value["expected_revision"] != expected or expected >= MAX_REVISION:
            fail(409)
        revision = expected + 1
        defaults = value["purpose_defaults"]
        references = self.model_references(defaults)
        authority = self.current("project.models.manage")
        current = authority.current_session
        record = {
            "tenant_id": self.tenant,
            "application_project_id": self.project,
            "revision": revision,
            "purpose_defaults": defaults,
        }
        self.domain.registry.validate("ProjectAgentDefaults", record)
        raw = canonical_json(record)
        self.db.execute(
            "INSERT INTO aep.project_agent_default_revisions "
            "(tenant_id,application_project_id,revision,previous_revision,record_bytes,"
            "record_sha256,request_digest,author_principal_id,author_session_hash,"
            "tenant_authorization_revision,project_authorization_revision,"
            "principal_authorization_revision,identity_provider_id,provider_revision,"
            "recovery_generation) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                self.tenant,
                self.project,
                revision,
                expected or None,
                raw,
                hashlib.sha256(raw).hexdigest(),
                request_digest,
                current.principal_id,
                current.session_id,
                authority.tenant_authorization_revision,
                authority.project_authorization_revision,
                current.authorization_revision,
                current.provider_id,
                current.provider_revision,
                current.recovery_generation,
            ),
        )
        for purpose in PURPOSES:
            original = references[purpose]
            self.db.execute(
                "INSERT INTO aep.project_agent_default_members "
                "(tenant_id,application_project_id,revision,purpose,selection,"
                "configuration_id,configuration_revision,candidate_digest) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    self.tenant,
                    self.project,
                    revision,
                    purpose,
                    None if defaults[purpose] is None else Jsonb(defaults[purpose]),
                    None if original is None else original.configuration_id,
                    None if original is None else original.revision,
                    None if original is None else original.candidate_digest,
                ),
            )
        if head is None:
            self.db.execute(
                "INSERT INTO aep.project_agent_default_heads VALUES (%s,%s,%s)",
                (self.tenant, self.project, revision),
            )
        else:
            self.db.execute(
                "UPDATE aep.project_agent_default_heads SET revision=%s "
                "WHERE tenant_id=%s AND application_project_id=%s",
                (revision, self.tenant, self.project),
            )
        return 200, record, self.location()


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/agent-defaults"

    def service(context, tenant, project):
        def refresh():
            # These are the same authority guards acquired at rank 10 by
            # session_context, not new resource locks or a second connection.
            return domain.current_project_authority(
                context.db,
                tenant,
                context.authority.current_session.session_id,
                project,
                content=True,
            )

        return ModelDefaults(context.db, domain, context.authority, refresh)

    @app.get(base, operation_id="get_project_agent_defaults")
    def get(request: Request, tenant_id: str, application_project_id: str):
        query(request)
        with domain.session_context(
            request, application_project_id, tenant_id, content=True, activity=False
        ) as context:
            return output(
                "ProjectAgentDefaults", service(context, tenant_id, application_project_id).get()
            )

    def save_transaction(request, tenant, project, value):
        with domain.session_context(request, project, tenant, content=True) as context:
            key = domain.mutation(request, context.view, "project.models.manage", origin)
            defaults = service(context, tenant, project)
            # Pre-acquire the project FK parent at authority rank, before the
            # retry lock and defaults/model heads. No lazy defaults row is made.
            context.db.execute(
                "SELECT application_project_id FROM aep.access_projects "
                "WHERE tenant_id=%s AND application_project_id=%s FOR SHARE",
                (tenant, project),
            ).fetchone()
            result = domain.admitted(
                context.db,
                context.view,
                key,
                "set_project_agent_defaults",
                defaults.location(),
                value,
                lambda digest: defaults.save(value, digest),
                validate_after_lock=lambda: defaults.current("project.models.manage"),
            )
            result = defaults.original_result(result)
            defaults.current("project.models.manage")
        return admitted_response(result)

    @app.post(base, operation_id="set_project_agent_defaults")
    async def set_defaults(request: Request, tenant_id: str, application_project_id: str):
        query(request)
        value = validate_update(
            domain.registry, await body(request, "ProjectAgentDefaultsUpdate", limit=BODY_LIMIT)
        )
        return await run_in_threadpool(
            save_transaction, request, tenant_id, application_project_id, value
        )
