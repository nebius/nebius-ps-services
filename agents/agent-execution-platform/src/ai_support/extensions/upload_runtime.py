"""Bounded raw ZIP ingestion outside all database transactions."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime
from urllib.parse import urlsplit

from anyio import CancelScope
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from ai_support.domain import fail, identifier
from ai_support.extensions.upload_calls import Calls
from ai_support.extensions.upload_custody import ExtensionCustody
from ai_support.extensions.upload_store import UploadStore
from ai_support.extensions.upload_types import IO_CHUNK_BYTES, MAX_BYTES, Observation, UploadIntent
from ai_support.s3_io import ObjectStoreBinding
from ai_support.upload_spool import Spool


def configure(value, domain, origin):
    if value is None:
        return None
    if (
        type(value) is not dict
        or set(value) != {"profile", "object_store", "max_bytes", "max_objects", "max_transfers"}
        or value["profile"] != "inert-zip-v1"
        or any(type(value[key]) is not int for key in ("max_bytes", "max_objects", "max_transfers"))
        or not MAX_BYTES <= value["max_bytes"] <= 2**53 - 1
        or not 1 <= value["max_objects"] <= 1_000_000
        or not 1 <= value["max_transfers"] <= 64
    ):
        raise ValueError("Invalid extension quarantine configuration")
    binding = ObjectStoreBinding.from_mapping(value["object_store"])
    endpoint = urlsplit(binding.endpoint_url)
    # A single installation row covers every scope and alias. Secrets and CA
    # rotation are not identities; no credential material enters PostgreSQL.
    physical = {
        "scheme": endpoint.scheme,
        "host": endpoint.hostname,
        "port": endpoint.port or (443 if endpoint.scheme == "https" else 80),
        "region": binding.region,
        "bucket": binding.bucket,
        "namespace": binding.namespace,
        "storage_binding_id": binding.storage_binding_id,
    }
    configuration = {
        key: value[key] for key in ("profile", "max_bytes", "max_objects", "max_transfers")
    }
    configuration["physical"] = physical
    return ExtensionUploads(domain, origin, configuration, ExtensionCustody(binding))


def headers(request):
    if request.query_params:
        fail(400)
    media = request.headers.getlist("content-type")
    if len(media) != 1 or media[0].strip().lower() != "application/zip":
        fail(415)
    encodings = request.headers.getlist("content-encoding")
    if encodings and encodings != ["identity"]:
        fail(415)
    values = request.headers.getlist("content-length")
    if len(values) > 1 or (
        values and (not values[0].isascii() or not values[0].isdecimal() or len(values[0]) > 12)
    ):
        fail(400)
    length = int(values[0]) if values else None
    if length is not None and not 1 <= length <= MAX_BYTES:
        fail(413 if length > MAX_BYTES else 422)
    return length


class ExtensionUploads:
    def __init__(self, domain, origin, configuration, storage):
        self.domain, self.origin, self.storage = domain, origin, storage
        self.store = UploadStore(domain, origin, configuration)

    def close(self):
        return self.storage.close()

    async def collect(self, request, scope):
        calls = Calls()
        claim = await calls.run(self.store.collect_claim, request, scope, identifier())
        if claim is None:
            calls.check()
            return
        observed = Observation(local_quiescent=True)
        try:
            calls.check()
            observed = Observation()
            observed = await calls.run(
                self.storage.run,
                "delete",
                UploadIntent(**claim["row"]["intent"]),
                claim["deadline"],
                version=claim["row"]["version"],
            )
            calls.check()
        finally:
            with CancelScope(shield=True):
                await calls.run(
                    self.store.release,
                    scope,
                    claim,
                    cleaned=True,
                    quiescent=observed.local_quiescent,
                    absent=observed.absent,
                )
        calls.check()

    async def upload(self, request, scope):
        calls = Calls()
        await calls.run(self.store.authorize, request, scope)
        calls.check()
        declared = headers(request)
        await self.collect(request, scope)
        claim = await calls.run(self.store.admit, request, scope, identifier())
        spool, quiescent = None, True
        try:
            calls.check()
            spool = Spool(MAX_BYTES)
            await calls.run(self.store.spooled, request, scope, claim, spool.binding())
            calls.check()
            digest, size = hashlib.sha256(), 0
            remaining = max(0, (claim["deadline"] - datetime.now(UTC)).total_seconds())
            async with asyncio.timeout(remaining):
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_BYTES or (declared is not None and size > declared):
                        fail(413)
                    digest.update(chunk)
                    for offset in range(0, len(chunk), IO_CHUNK_BYTES):
                        spool.write(chunk[offset : offset + IO_CHUNK_BYTES])
            if size == 0 or (declared is not None and size != declared):
                fail(422)
            sealed = await calls.run(spool.seal, digest.hexdigest(), size)
            calls.check()
            row = await calls.run(
                self.store.prepare, request, scope, claim, digest.hexdigest(), size
            )
            calls.check()
            if row["receipt"] is not None:
                receipt = await calls.run(self.store.publish, request, scope, claim)
                calls.check()
                return receipt
            intent = UploadIntent(**row["intent"])
            version = row["version"]
            if row["put_state"] == "prepared":
                await calls.run(self.store.dispatch, request, scope, claim)
                if calls.cancelled:
                    # The durable dispatch committed, but this owner has not
                    # invoked its one remote PUT. Settle that exact no-send.
                    await calls.run(
                        self.store.observed,
                        scope,
                        claim,
                        Observation(sent=False, local_quiescent=True),
                        put=True,
                    )
                    calls.check()
                quiescent = False
                result = await calls.run(
                    self.storage.run, "put", intent, claim["deadline"], spool=sealed
                )
                quiescent = result.local_quiescent
                await calls.run(self.store.observed, scope, claim, result, put=True)
                calls.check()
                if not quiescent or result.sent is False:
                    fail(503)
                version = result.version
            await calls.run(self.store.authorize, request, scope)
            calls.check()
            quiescent = False
            result = await calls.run(
                self.storage.run, "verify", intent, claim["deadline"], version=version
            )
            quiescent = result.local_quiescent
            if result.verified and result.version is not None:
                await calls.run(self.store.observed, scope, claim, result)
            calls.check()
            receipt = await calls.run(self.store.publish, request, scope, claim, result)
            calls.check()
            return receipt
        except (TimeoutError, ClientDisconnect):
            fail(400)
        finally:
            with CancelScope(shield=True):
                cleaned = spool.cleanup() if spool is not None and quiescent else spool is None
                await calls.run(
                    self.store.release, scope, claim, cleaned=cleaned, quiescent=quiescent
                )
            calls.check()


def install_routes(app, domain, uploads, *, output, origin):
    async def perform(request, tenant_id, application_project_id=None):
        scope = (tenant_id, application_project_id)
        if uploads is None:
            # Absent configuration is unavailable only after current authority
            # is checked, and never causes body receipt or storage admission.
            await run_in_threadpool(UploadStore(domain, origin, {}).authorize, request, scope)
            fail(503)
        receipt = await uploads.upload(request, scope)
        response = output("ExtensionUploadReceipt", receipt)
        response.status_code = 201
        response.headers["Idempotency-Key-Expires-At"] = receipt["expires_at"]
        return response

    @app.post("/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/uploads")
    async def project(request: Request, tenant_id: str, application_project_id: str):
        return await perform(request, tenant_id, application_project_id)

    @app.post("/v1/tenants/{tenant_id}/foundation/uploads")
    async def foundation(request: Request, tenant_id: str):
        return await perform(request, tenant_id)
