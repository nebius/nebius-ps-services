"""One synchronous owner for source-bound, unqualified project model drafts."""

import hashlib
from contextlib import suppress
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.domain import fail, identifier
from ai_support.model_configurations.policy import (
    LIMITS,
    candidate_digest,
    exact_integer,
    resolve_settings,
    source_pins,
    unavailable_views,
)
from ai_support.model_connections.service import (
    PAGE_BYTES,
    validate_identity,
    validate_text,
    wire_size,
)
from ai_support.pagination import Page


def validate_save(value, identity=None):
    """One family validator before any receipt lookup, including exact replay."""
    if identity is not None:
        validate_identity(identity)
        if not exact_integer(value["expected_revision"], 1):
            fail(422)
    validate_text(value)
    # Canonical JSON equates integral floats with integers; reject them before
    # a receipt can bypass the new-save settings checks.
    if any(
        not exact_integer(value["settings"][field], 0 if field == "max_cost_microunits" else 1)
        for field in LIMITS
    ):
        fail(422)


class ModelConfigurations:
    def __init__(self, db, domain, session, project, approvals):
        self.db, self.domain, self.session = db, domain, session
        self.tenant, self.project, self.approvals = session["tenant_id"], project, approvals

    def require(self, permission):
        if permission not in (self.session["project_permissions"] or {}).get("permissions", []):
            fail(403)

    def location(self, identity):
        return (
            f"/v1/tenants/{quote(self.tenant, safe='')}/projects/{quote(self.project, safe='')}"
            f"/model-configurations/{quote(identity, safe='')}"
        )

    def select(self):
        return (
            "SELECT h.configuration_id,h.environment_id,h.revision,r.settings,"
            "r.candidate_digest,h.active_revision,h.credential_generation,h.state,h.blocking_codes "
            "FROM aep.project_model_configurations h JOIN aep.project_model_revisions r "
            "USING (tenant_id,application_project_id,configuration_id,revision) "
            "WHERE h.tenant_id=%s AND h.application_project_id=%s "
        )

    def record(self, row):
        identity, environment, revision, settings, digest, active, generation, state, blockers = row
        return {
            "configuration_id": identity,
            "tenant_id": self.tenant,
            "application_project_id": self.project,
            "environment_id": environment,
            "revision": revision,
            "candidate_digest": digest,
            "settings": settings,
            "credential_generation": generation,
            "active_revision": active,
            "state": state,
            "blocking_codes": blockers,
            **unavailable_views(),
        }

    def get(self, identity):
        self.require("project.models.read")
        validate_identity(identity)
        row = self.db.execute(
            self.select() + "AND h.configuration_id=%s",
            (self.tenant, self.project, identity),
        ).fetchone()
        if row is None:
            fail(404)
        return self.record(row)

    def listing(self, page):
        self.require("project.models.read")
        rows: list[tuple[bytes, dict[str, object]]] = []
        used = 0
        with self.db.cursor(name="project_model_page") as result:
            result.itersize = 1
            result.execute(
                self.select() + "AND h.page_key>%s ORDER BY h.page_key LIMIT %s",
                (self.tenant, self.project, page.after, page.limit + 1),
            )
            for row in result:
                record = self.record(row)
                size = wire_size(record) + 1
                if rows and used + size > PAGE_BYTES:
                    page.limit = len(rows)
                    rows.append((b"", record))
                    break
                rows.append((hashlib.sha256(row[0].encode()).digest(), record))
                used += size
        return page.response(rows)

    def connection(self, settings, environment):
        # Protect the mutable head, then read the precise immutable revision in
        # a fresh READ COMMITTED statement after any concurrent writer finishes.
        head = self.db.execute(
            "SELECT revision,state FROM aep.model_connections "
            "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s FOR SHARE",
            (self.tenant, self.project, settings["connection_id"]),
        ).fetchone()
        if head is None:
            fail(404)
        if head[1] in ("disabled", "revoked"):
            fail(409)
        previous = self.db.execute(
            "SELECT settings,credential_connection_id FROM aep.model_connection_revisions "
            "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s AND revision=%s",
            (self.tenant, self.project, settings["connection_id"], head[0]),
        ).fetchone()
        if previous is None:
            raise ValueError("Model connection head has no owned revision")
        if (
            previous[0]["environment_id"] != environment
            or previous[0]["provider_profile_id"] != settings["provider_profile_id"]
        ):
            fail(422)
        return head[0], previous[0], previous[1]

    def save(self, value, identity=None):
        self.require("project.models.manage")
        settings = value["settings"]
        revising = identity is not None
        revision, active, generation, previous_binding = 1, None, None, None
        if identity is None:
            identity, environment = identifier(), value["environment_id"]
        else:
            # Resolve only immutable scope before acquiring mutable heads. All
            # model paths lock the connection first; the later head/CAS read
            # must still recheck the exact scope and revision after any wait.
            scope = self.db.execute(
                "SELECT environment_id FROM aep.project_model_configurations "
                "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s",
                (self.tenant, self.project, identity),
            ).fetchone()
            if scope is None:
                fail(404)
            environment = scope[0]
        policy, binding_digest = resolve_settings(
            self.approvals,
            settings,
            tenant=self.tenant,
            project=self.project,
            environment=environment,
        )
        connection = self.connection(settings, environment)
        if revising:
            head = self.db.execute(
                "SELECT revision,environment_id,active_revision,state,credential_generation FROM aep.project_model_configurations "
                "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s FOR UPDATE",
                (self.tenant, self.project, identity),
            ).fetchone()
            if head is None:
                fail(404)
            if head[0] != value["expected_revision"] or head[1] != environment:
                fail(409)
            if head[3] in ("disabled", "revoked"):
                fail(409)
            previous = self.db.execute(
                "SELECT source_pins FROM aep.project_model_revisions "
                "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s "
                "AND revision=%s",
                (self.tenant, self.project, identity, head[0]),
            ).fetchone()
            if previous is None:
                raise ValueError("Model configuration head has no owned revision")
            previous_binding = previous[0]["effective_binding_sha256"]
            revision, environment, active, generation = head[0] + 1, head[1], head[2], head[4]
        if not exact_integer(revision, 1):
            fail(409)
        pins = source_pins(
            policy,
            tenant=self.tenant,
            project=self.project,
            environment=environment,
            settings=settings,
            connection=connection,
            binding_digest=binding_digest,
        )
        self.domain.registry.validate("ProjectModelDraftSourcePins", pins)
        credentials_required = (
            previous_binding is not None and previous_binding != pins["effective_binding_sha256"]
        )
        if credentials_required:
            self.require("project.credentials.manage")
        digest = candidate_digest(
            tenant=self.tenant,
            project=self.project,
            environment=environment,
            settings=settings,
            pins=pins,
        )
        record = self.record(
            (
                identity,
                environment,
                revision,
                settings,
                digest,
                active,
                generation,
                "draft",
                ["configuration_not_checked"],
            )
        )
        self.domain.registry.validate("ProjectModelConfiguration", record)
        if wire_size(record) > PAGE_BYTES - 1:
            fail(413)
        self.db.execute(
            "INSERT INTO aep.project_model_revisions "
            "(tenant_id,application_project_id,configuration_id,revision,settings,candidate_digest,"
            "source_pins,requires_credentials_manage,connection_id,connection_revision) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                self.tenant,
                self.project,
                identity,
                revision,
                Jsonb(settings),
                digest,
                Jsonb(pins),
                credentials_required,
                settings["connection_id"],
                pins["connection_revision"],
            ),
        )
        if revision == 1:
            self.db.execute(
                "INSERT INTO aep.project_model_configurations "
                "(tenant_id,application_project_id,configuration_id,environment_id,revision,"
                "state,blocking_codes,page_key) "
                "VALUES (%s,%s,%s,%s,1,'draft',%s,%s)",
                (
                    self.tenant,
                    self.project,
                    identity,
                    environment,
                    Jsonb(record["blocking_codes"]),
                    hashlib.sha256(identity.encode()).digest(),
                ),
            )
        else:
            self.db.execute(
                "UPDATE aep.project_model_configurations SET revision=%s,"
                "state='draft',blocking_codes=%s "
                "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s",
                (revision, Jsonb(record["blocking_codes"]), self.tenant, self.project, identity),
            )
        return 200, record, self.location(identity)

    def authorize_result(self, record):
        """Receipts bypass save: recheck the original transition, never today's head."""
        if (record["tenant_id"], record["application_project_id"]) != (self.tenant, self.project):
            raise ValueError("Model receipt scope differs")
        original = self.db.execute(
            "SELECT requires_credentials_manage,candidate_digest FROM aep.project_model_revisions "
            "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s AND revision=%s",
            (self.tenant, self.project, record["configuration_id"], record["revision"]),
        ).fetchone()
        if original is None or original[1] != record["candidate_digest"]:
            raise ValueError("Model receipt has no exact owned candidate")
        if original[0]:
            self.require("project.credentials.manage")


def install_routes(
    app,
    domain,
    approvals,
    *,
    body,
    query,
    output,
    admitted_response,
    origin,
    qualification_relay=None,
):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/model-configurations"

    # Transport availability permits admission, never a send or qualification.
    if qualification_relay is not None:
        from ai_support.model_configurations.qualification_relay import QualificationRelay

        if type(qualification_relay) is not QualificationRelay:
            raise ValueError("Invalid model qualification relay")

    @app.get(base, operation_id="list_project_model_configurations")
    def listing(request: Request, tenant_id: str, application_project_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            visible,
        ):
            service = ModelConfigurations(db, domain, session, application_project_id, approvals)
            service.require("project.models.read")
            page = Page(
                request,
                domain.secret,
                session,
                visible,
                "model-configurations",
                application_project_id,
            )
            return output("ProjectModelConfigurationPage", service.listing(page))

    @app.get(base + "/{id}", operation_id="get_project_model_configuration")
    def get(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            return output(
                "ProjectModelConfiguration",
                ModelConfigurations(db, domain, session, application_project_id, approvals).get(id),
            )

    def save_transaction(request, tenant, project, value, identity):
        with domain.session(request, project, tenant, content=True) as (db, session, _):
            key = domain.mutation(request, session, "project.models.manage", origin)
            validate_save(value, identity)
            service = ModelConfigurations(db, domain, session, project, approvals)
            operation = (
                "create_" if identity is None else "revise_"
            ) + "project_model_configuration"
            result = domain.admitted(
                db,
                session,
                key,
                operation,
                request.url.path,
                value,
                lambda _: service.save(value, identity),
            )
            service.authorize_result(result[1])
        return admitted_response(result)

    async def save(request, tenant, project, identity=None):
        query(request)
        value = await body(
            request,
            "ProjectModelConfigurationCreate"
            if identity is None
            else "ProjectModelConfigurationRevision",
        )
        return await run_in_threadpool(save_transaction, request, tenant, project, value, identity)

    @app.post(base, operation_id="create_project_model_configuration")
    async def create(request: Request, tenant_id: str, application_project_id: str):
        return await save(request, tenant_id, application_project_id)

    @app.post(base + "/{id}/revisions", operation_id="revise_project_model_configuration")
    async def revise(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await save(request, tenant_id, application_project_id, id)

    def operation_transaction(request, tenant, project, identity, value, kind):
        from ai_support.model_configurations.qualification_store import ModelOperations

        with domain.session(request, project, tenant, content=True) as (db, session, _):
            key = domain.mutation(request, session, "project.models.manage", origin)
            validate_identity(identity)
            validate_text(value)
            if not exact_integer(value["expected_revision"], 1):
                fail(422)
            service = ModelConfigurations(db, domain, session, project, approvals)
            operations = ModelOperations(service, request)

            def admit(_):
                if kind == "activate":
                    from ai_support.model_configurations.publication_admission import (
                        admit_publication,
                    )

                    return admit_publication(service, request, identity, value)
                return operations.admit(kind, identity, value, relay=qualification_relay)

            result = domain.admitted(
                db,
                session,
                key,
                kind + "_project_model_configuration",
                request.url.path,
                value,
                admit,
            )
            operations.authorize(result[1])
        return result

    async def operation(request, tenant, project, identity, kind):
        query(request)
        value = await body(request, "ProjectModelConfigurationCommand")
        result = await run_in_threadpool(
            operation_transaction, request, tenant, project, identity, value, kind
        )
        if kind == "probe" and qualification_relay is not None and result[1]["state"] == "accepted":
            from ai_support.model_configurations.qualification_relay import QualificationRelayError

            # Transport uncertainty preserves the immutable admission. It does
            # not invent completion or authorize another provider attempt.
            with suppress(QualificationRelayError):
                # SQL has committed. Exact HTTP replay may redeliver only this
                # selector; C10's durable claim alone decides whether a send is new.
                await qualification_relay.execute(
                    tenant_id=tenant,
                    application_project_id=project,
                    operation_id=result[1]["operation_id"],
                )
        return admitted_response(result)

    @app.post(base + "/{id}/validate", operation_id="validate_project_model_configuration")
    async def validate(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await operation(request, tenant_id, application_project_id, id, "validate")

    @app.post(base + "/{id}/probe", operation_id="probe_project_model_configuration")
    async def probe(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await operation(request, tenant_id, application_project_id, id, "probe")

    @app.post(base + "/{id}/disable", operation_id="disable_project_model_configuration")
    async def disable(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await operation(request, tenant_id, application_project_id, id, "disable")

    @app.post(base + "/{id}/activate", operation_id="activate_project_model_configuration")
    async def activate(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await operation(request, tenant_id, application_project_id, id, "activate")

    @app.get(base + "/operations/{id}", operation_id="get_project_model_operation")
    def operation_status(request: Request, tenant_id: str, application_project_id: str, id: str):
        from ai_support.model_configurations.qualification_store import ModelOperations

        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            service = ModelConfigurations(db, domain, session, application_project_id, approvals)
            return output("ProjectModelOperation", ModelOperations(service, request).get(id))
