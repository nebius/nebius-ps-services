"""Inert tenant candidates, with one immutable history and an unchanged active head."""

import copy
import hashlib
import json
import re
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.contracts import canonical_json
from ai_support.domain import fail, identifier
from ai_support.federation_drafts.credentials import (
    absent_credential,
    credential_metadata,
    unresolved_location,
)
from ai_support.login_connections import (
    LoginContractError,
    derive_callback,
    validate_reservation,
    validate_revision,
)
from ai_support.pagination import Page

PAGE_BYTES = 1024 * 1024 - 2048


def require_manage(session):
    if "tenant.federation.manage" not in session["governance_permissions"]:
        fail(403)


def validate_text(value):
    if any(isinstance(item, str) and "\x00" in item for item in value.values()):
        fail(422)
    if not value["display_name"].strip():
        fail(422)


class FederationDrafts:
    def __init__(self, db, domain, session, profiles, origin, testing, activation):
        self.db, self.domain, self.session = db, domain, session
        self.tenant, self.profiles, self.origin = session["tenant_id"], profiles, origin
        self.testing = testing
        self.activation = activation

    def profile(self, identity):
        if self.profiles is None:
            fail(503)
        profile = self.profiles.get(identity)
        if profile is None:
            fail(422)
        return profile

    def location(self, identity):
        return f"/v1/tenants/{quote(self.tenant, safe='')}/access/identity-providers/{quote(identity, safe='')}"

    @staticmethod
    def record(candidate, runtime, metadata=None, status=None):
        result = copy.deepcopy(candidate)
        # These fields belong to the active identity/credential owner, not a candidate edit.
        for key in ("active_revision", "first_activated_at"):
            result[key] = copy.deepcopy(runtime[key])
        result["credential"] = (
            credential_metadata(metadata, status) if metadata is not None else absent_credential()
        )
        return result

    def select(self):
        return (
            "SELECT i.identity_provider_id,r.record,i.connection,c.metadata,c.status FROM aep.identity_providers i "
            "JOIN aep.federation_revisions r ON r.tenant_id=i.tenant_id "
            "AND r.identity_provider_id=i.identity_provider_id AND r.revision=i.candidate_revision "
            "LEFT JOIN aep.federation_credentials c ON c.tenant_id=i.tenant_id "
            "AND c.identity_provider_id=i.identity_provider_id AND c.generation=i.candidate_credential_generation "
            "WHERE i.tenant_id=%s "
        )

    def get(self, identity):
        if re.fullmatch(r"[A-Za-z0-9_-]{1,512}", identity) is None:
            fail(422)
        row = self.db.execute(
            self.select() + "AND i.identity_provider_id=%s", (self.tenant, identity)
        ).fetchone()
        if row is None:
            fail(404)
        record = self.record(row[1], row[2], row[3], row[4])
        return self.project(identity, record)

    def project(self, identity, record):
        result = self.activation.project(self.db, self.tenant, identity, record)
        if result["state"] == "active":
            return result
        return self.testing.project(self.db, self.tenant, identity, result)

    def listing(self, page):
        rows: list[tuple[bytes, dict[str, object]]] = []
        used = 0
        with self.db.cursor(name="federation_page") as results:
            results.itersize = 1
            results.execute(
                self.select() + "AND sha256(convert_to(i.identity_provider_id,'UTF8'))>%s "
                "ORDER BY sha256(convert_to(i.identity_provider_id,'UTF8')) LIMIT %s",
                (self.tenant, page.after, page.limit + 1),
            )
            for identity, candidate, runtime, metadata, status in results:
                record = self.project(identity, self.record(candidate, runtime, metadata, status))
                size = (
                    len(json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode()) + 1
                )
                if size > PAGE_BYTES:
                    fail(413)
                if rows and used + size > PAGE_BYTES:
                    page.limit = len(rows)
                    rows.append((b"", record))
                    break
                rows.append((hashlib.sha256(identity.encode()).digest(), record))
                used += size
        return page.response(rows)

    def save(self, value, profile, identity=None):
        if identity is None:
            identity = identifier()
            record = {
                "tenant_id": self.tenant,
                "identity_provider_id": identity,
                **value,
                "redirect_uri": derive_callback(self.origin, identity),
                "scopes": ["openid", "profile", "email"],
                "revision": 1,
                "active_revision": None,
                "state": "draft",
                "credential": {
                    "credential_generation": 0,
                    "status": "absent",
                    "expires_at": None,
                    "method": "client_secret",
                    "expires_at_source": "unknown",
                    "certificate_sha256": None,
                },
                "test_receipt_id": None,
                "metadata_digest": profile.data["metadata_digest"],
                "first_activated_at": None,
            }
            operation = "create_federation_draft"
        else:
            locked = self.db.execute(
                "SELECT candidate_revision,connection FROM aep.identity_providers "
                "WHERE tenant_id=%s AND identity_provider_id=%s FOR UPDATE",
                (self.tenant, identity),
            ).fetchone()
            if locked is None:
                fail(404)
            if locked[0] != value["expected_revision"]:
                fail(409)
            row = self.db.execute(
                "SELECT record FROM aep.federation_revisions WHERE tenant_id=%s "
                "AND identity_provider_id=%s AND revision=%s",
                (self.tenant, identity, locked[0]),
            ).fetchone()
            if row is None:
                raise ValueError("Federation candidate has no owned history")
            record = self.record(row[0], locked[1])
            try:
                validate_revision(record, value, profile=profile)
            except LoginContractError:
                fail(422)
            record.update(
                {key: value[key] for key in ("display_name", "client_id", "provider_profile_id")}
            )
            record.update(
                revision=locked[0] + 1,
                state="draft",
                test_receipt_id=None,
                metadata_digest=profile.data["metadata_digest"],
            )
            operation = "revise_federation_draft"
        settings = {
            key: record[key]
            for key in (
                "tenant_id",
                "identity_provider_id",
                "display_name",
                "entra_directory_id",
                "client_id",
                "provider_kind",
                "provider_profile_id",
                "issuer",
                "redirect_uri",
                "scopes",
                "metadata_digest",
            )
        }
        record["draft_digest"] = hashlib.sha256(canonical_json(settings)).hexdigest()
        self.domain.registry.validate("FederationConnection", record)
        document = {
            **profile.data,
            "id_token_algorithms": list(profile.data["id_token_algorithms"]),
        }
        if operation == "create_federation_draft":
            self.db.execute(
                "INSERT INTO aep.identity_providers "
                "(tenant_id,identity_provider_id,state,revision,connection,profile,credential_location) "
                "VALUES (%s,%s,'draft',1,%s,%s,NULL)",
                (self.tenant, identity, Jsonb(record), Jsonb(document)),
            )
        else:
            self.db.execute(
                "INSERT INTO aep.federation_revisions VALUES (%s,%s,%s,%s,%s)",
                (self.tenant, identity, record["revision"], Jsonb(record), Jsonb(document)),
            )
            self.db.execute(
                "UPDATE aep.identity_providers SET candidate_revision=%s,candidate_credential_generation=NULL "
                "WHERE tenant_id=%s AND identity_provider_id=%s",
                (record["revision"], self.tenant, identity),
            )
        event = {
            "event_id": identifier(),
            "tenant_id": self.tenant,
            "actor_id": self.session["principal_id"],
            "operation": operation,
            "outcome": "succeeded",
            "resource_id": identity,
            "revision": record["revision"],
            "occurred_at": datetime.now(UTC).isoformat(),
            "changed_permissions": [],
        }
        self.domain.registry.validate("AccessAuditEvent", event)
        for table in ("federation_audit", "federation_outbox"):
            self.db.execute(
                f"INSERT INTO aep.{table} VALUES (%s,%s,%s,%s,%s)",
                (self.tenant, event["event_id"], identity, record["revision"], Jsonb(event)),
            )
        return 200, record, self.location(identity)


def install_routes(
    app, domain, *, profiles, body, query, output, admitted_response, origin, testing, activation
):
    base = "/v1/tenants/{tenant_id}/access/identity-providers"

    @app.get(base, operation_id="list_federation_connections")
    def listing(request: Request, tenant_id: str):
        with domain.session(request, tenant=tenant_id) as (db, session, visible):
            require_manage(session)
            page = Page(request, domain.secret, session, visible, "federation-connections", None)
            return output(
                "FederationConnectionPage",
                FederationDrafts(
                    db, domain, session, profiles, origin, testing, activation
                ).listing(page),
            )

    @app.get(base + "/{id}", operation_id="get_federation_connection")
    def get(request: Request, tenant_id: str, id: str):
        query(request)
        with domain.session(request, tenant=tenant_id) as (db, session, _):
            require_manage(session)
            response = output(
                "FederationConnection",
                FederationDrafts(db, domain, session, profiles, origin, testing, activation).get(
                    id
                ),
            )
            location = unresolved_location(db, tenant_id, id)
            if location:
                response.headers["Location"] = location
            return response

    def save_transaction(request, tenant, value, identity):
        with domain.session(request, tenant=tenant) as (db, session, _):
            key = domain.mutation(request, session, "tenant.federation.manage", origin)
            validate_text(value)
            service = FederationDrafts(db, domain, session, profiles, origin, testing, activation)
            profile = service.profile(value["provider_profile_id"])
            if identity is None:
                try:
                    validate_reservation(value, profile=profile)
                except LoginContractError:
                    fail(422)
                kind = value["provider_kind"]
            else:
                if type(value["expected_revision"]) is not int:
                    fail(422)
                current = service.get(identity)
                if current["issuer"] != profile.data["issuer"]:
                    fail(422)
                kind = current["provider_kind"]
            if kind != "oidc":
                fail(503)  # The installed provider owner qualifies generic OIDC only.
            result = domain.admitted(
                db,
                session,
                key,
                "create_federation_draft" if identity is None else "revise_federation_draft",
                request.url.path,
                value,
                lambda _: service.save(value, profile, identity),
            )
        return admitted_response(result)

    async def save(request, tenant, identity=None):
        query(request)
        value = await body(
            request, "FederationCreate" if identity is None else "FederationDraftCommand"
        )
        return await run_in_threadpool(save_transaction, request, tenant, value, identity)

    @app.post(base, operation_id="create_federation_draft")
    async def create(request: Request, tenant_id: str):
        return await save(request, tenant_id)

    @app.post(base + "/{id}/draft", operation_id="revise_federation_draft")
    async def revise(request: Request, tenant_id: str, id: str):
        return await save(request, tenant_id, id)
