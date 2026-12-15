"""Bounded upload orchestration outside every database transaction."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime
from urllib.parse import quote

from anyio import CancelScope
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from starlette.responses import StreamingResponse

from ai_support.cloud_workspaces.upload_commands import UploadCommands
from ai_support.cloud_workspaces.upload_gc import UploadCollector
from ai_support.cloud_workspaces.upload_store import UploadStore, validate_admission
from ai_support.cloud_workspaces.upload_types import (
    IO_CHUNK_BYTES,
    PROFILE_ID,
    ScanHandle,
    ScanIntent,
    ScanObservation,
    StorageVersion,
    VerifiedCustody,
    WriteIntent,
)
from ai_support.contracts import canonical_json
from ai_support.domain import fail, identifier
from ai_support.upload_spool import Spool


class DownloadResponse(StreamingResponse):
    """Own the finite delivery window and cleanup even before first iteration."""

    def __init__(self, content, *, deadline, cleanup, **kwargs):
        super().__init__(content, **kwargs)
        self.deadline, self.cleanup = deadline, cleanup

    async def __call__(self, scope, receive, send):
        try:
            remaining = max(0, (self.deadline - datetime.now(UTC)).total_seconds())
            async with asyncio.timeout(remaining):
                await super().__call__(scope, receive, send)
        except TimeoutError:
            pass  # Finite delivery ends; Content-Length prevents false completeness.
        finally:
            try:
                await self.body_iterator.aclose()
            finally:
                await self.cleanup()


def _same_source(selected, current):
    """Keep one immutable original across transactions, independent of writer cleanup."""
    for field in (
        "principal_id",
        "upload_id",
        "file_id",
        "artifact_id",
        "object_version",
        "expected_bytes",
        "record",
        "intent",
        "custody",
        "scan_intent",
        "scan_handle",
        "scan_observation",
    ):
        if canonical_json(selected[field]) != canonical_json(current[field]):
            fail(409)


def configure(profile, store_binding, scanner_binding, quota, domain, origin):
    supplied = (profile, store_binding, scanner_binding, quota)
    if all(value is None for value in supplied):
        return None
    if (
        any(value is None for value in supplied)
        or profile != PROFILE_ID
        or type(quota) is not int
        or not 1 <= quota <= 2**53 - 1
    ):
        raise ValueError("Invalid private workspace upload configuration")
    # Closed adapters are loaded only for the explicitly selected local profile.
    from ai_support.cloud_workspaces.custody import ObjectStoreBinding, S3Custody
    from ai_support.cloud_workspaces.scanner import LocalScanner, ScannerBinding

    return WorkspaceUploads(
        domain,
        origin,
        quota,
        S3Custody(ObjectStoreBinding.from_mapping(store_binding)),
        LocalScanner(ScannerBinding.from_mapping(scanner_binding)),
    )


class WorkspaceUploads:
    def __init__(self, domain, origin, quota, storage, scanner):
        self.domain, self.quota, self.storage, self.scanner = domain, quota, storage, scanner
        self.storage_binding_id = storage.binding.storage_binding_id
        self.commands = UploadCommands(domain, self, origin)

    def close(self):
        try:
            self.storage.close()
        finally:
            self.scanner.close()

    def admission_check(self, request, scope, value):
        with self.domain.session(request, scope[1], scope[0], content=True) as (db, session, _):
            store = UploadStore(db, self.domain, session, scope[1], scope[2])
            store.authorize("project.workspaces.write")
            key = self.domain.mutation(
                request, session, "project.workspaces.write", self.commands.origin
            )
            store.workspace()
            validate_admission(value)
            previous = self.commands.previous(store, request, key, "admit_workspace_upload", value)
            if previous:
                store.upload(previous[1]["upload_id"])
            return previous

    async def before_admission(self, request, scope, value):
        previous = await run_in_threadpool(self.admission_check, request, scope, value)
        if previous is None:
            await UploadCollector(self).collect(request, scope)
        return previous

    async def release(self, scope, row, attempt, worker, spool, quiescent):
        """Request cancellation cannot abandon cleanup of a positively reaped worker."""
        with CancelScope(shield=True):
            cleaned = spool.cleanup() if spool is not None and quiescent else spool is None
            await run_in_threadpool(
                self.commands.release,
                scope,
                row["principal_id"],
                row["upload_id"],
                attempt,
                worker,
                quiescent=quiescent,
                cleaned=cleaned,
            )
        return cleaned

    async def recover(self, request, scope, row, *, download=False):
        worker, spool, quiescent, transferred = identifier(), None, True, False
        prepared = await run_in_threadpool(
            self.commands.prepare,
            request,
            scope,
            row["file_id"] if download else row["upload_id"],
            worker,
            "download" if download else "recover",
        )
        if not prepared["owned"]:
            return None
        selected = row
        attempt, row = prepared["attempt"], prepared["row"]
        try:
            if download:
                _same_source(selected, row)
            spool = Spool(row["expected_bytes"])
            await run_in_threadpool(
                self.commands.spooled,
                request,
                scope,
                row["upload_id"],
                attempt,
                worker,
                spool.binding(),
                download=download,
            )
            permit = await run_in_threadpool(
                self.commands.dispatch,
                request,
                scope,
                row["upload_id"],
                attempt,
                worker,
                download=download,
            )
            if permit is None:
                return None
            quiescent = False
            # The SDK owner bounds and reaps its worker; no outer timeout abandons it.
            with CancelScope(shield=True):
                if download:
                    result = await run_in_threadpool(
                        self.storage.read_verified,
                        VerifiedCustody.from_record(row["custody"]),
                        spool.fd,
                        attempt["deadline"],
                    )
                else:
                    result = await run_in_threadpool(
                        self.storage.recover,
                        WriteIntent(**row["intent"]),
                        spool.fd,
                        attempt["deadline"],
                    )
                quiescent = result.local_quiescent is True
            if result.state != "verified" or result.custody is None or not quiescent:
                return None
            if download and (
                result.blocking_code is not None
                or type(result.custody) is not VerifiedCustody
                or type(result.custody.version) is not StorageVersion
                or type(result.custody.bytes) is not int
                or asdict(result.custody) != row["custody"]
            ):
                return None
            try:
                verified = await run_in_threadpool(
                    spool.seal, row["intent"]["expected_sha256"], row["expected_bytes"]
                )
            except ValueError:
                return None
            if download:
                # Exact current source authority is checked again after the read.
                await run_in_threadpool(self.check_download, request, scope, row["file_id"], row)
            else:
                await run_in_threadpool(
                    self.commands.custody, request, scope, row["upload_id"], result
                )
            result_tuple = spool, verified, row, attempt, worker, quiescent
            transferred = True
            return result_tuple
        finally:
            if not transferred:
                await self.release(scope, row, attempt, worker, spool, quiescent)

    async def upload(self, request, tenant, project, workspace, upload_id):
        scope, worker = (tenant, project, workspace), identifier()
        if request.headers.get("content-type", "").strip().lower() != "application/octet-stream":
            fail(415)
        prepared = await run_in_threadpool(
            self.commands.prepare,
            request,
            scope,
            upload_id,
            worker,
            "put",
            operation="upload_workspace_content",
        )
        if "receipt" in prepared:
            return prepared["receipt"]
        row, semantic = prepared["row"], prepared["semantic"]
        if prepared["owned"]:
            attempt, spool, quiescent = prepared["attempt"], None, True
            try:
                spool = Spool(row["expected_bytes"])
                await run_in_threadpool(
                    self.commands.spooled,
                    request,
                    scope,
                    upload_id,
                    attempt,
                    worker,
                    spool.binding(),
                )
                remaining = (attempt["deadline"] - datetime.now(UTC)).total_seconds()
                if remaining <= 0:
                    fail(410)
                try:
                    async with asyncio.timeout(remaining):
                        async for chunk in request.stream():
                            spool.write(chunk)
                    verified = await run_in_threadpool(
                        spool.seal, row["intent"]["expected_sha256"], row["expected_bytes"]
                    )
                except (TimeoutError, ClientDisconnect, ValueError):
                    raise HTTPException(422) from None
                permit = await run_in_threadpool(
                    self.commands.dispatch, request, scope, upload_id, attempt, worker
                )
                if permit is not None:
                    quiescent = False
                    with CancelScope(shield=True):
                        result = await run_in_threadpool(
                            self.storage.put_once,
                            WriteIntent(**row["intent"]),
                            verified,
                            attempt["deadline"],
                        )
                        quiescent = result.local_quiescent
                    try:
                        await run_in_threadpool(
                            self.commands.put_finished, request, scope, upload_id, result
                        )
                    except HTTPException as error:
                        if error.status_code not in (401, 403, 404, 410):
                            raise
                        with CancelScope(shield=True):
                            await run_in_threadpool(
                                self.commands.put_not_dispatched,
                                scope,
                                row["principal_id"],
                                upload_id,
                                attempt,
                                result,
                            )
                        raise
            finally:
                await self.release(scope, row, attempt, worker, spool, quiescent)
        # An uncertain/new-key call observes the same never-reused object. It never resends it.
        recovered = await self.recover(request, scope, row)
        if recovered is not None:
            spool, _verified, observed_row, attempt, worker, quiescent = recovered
            await self.release(scope, observed_row, attempt, worker, spool, quiescent)
        return await run_in_threadpool(
            self.commands.finish, request, scope, upload_id, "upload_workspace_content", semantic
        )

    async def complete(self, request, tenant, project, workspace, upload_id, value):
        scope, worker = (tenant, project, workspace), identifier()
        # A receipt lookup does not acquire a transfer slot or contact custody.
        with_request = await run_in_threadpool(
            self.completion_preflight, request, scope, upload_id, value
        )
        if with_request[0] is not None:
            return with_request[0]
        row = with_request[1]
        if row["scan_state"] != "cleaned":
            recovered = await self.recover(request, scope, row)
            if recovered is not None:
                spool, verified, row, transfer, transfer_worker, local_quiescent = recovered
                try:
                    row, attempt, owned = await run_in_threadpool(
                        self.commands.scan_prepare, request, scope, upload_id, worker
                    )
                    if attempt is not None:
                        intent = ScanIntent.from_record(row["scan_intent"])
                        handle = ScanHandle(**row["scan_handle"]) if row["scan_handle"] else None
                        refused = False
                        if owned:
                            permit = await run_in_threadpool(
                                self.commands.dispatch,
                                request,
                                scope,
                                upload_id,
                                attempt,
                                worker,
                                scan=True,
                            )
                            if permit is not None:
                                local_quiescent = False
                                with CancelScope(shield=True):
                                    started = await run_in_threadpool(
                                        self.scanner.start, intent, verified
                                    )
                                    handle, local_quiescent = (
                                        started.handle,
                                        started.local_quiescent,
                                    )
                                    if started.dispatched is False and started.local_quiescent:
                                        refused = await run_in_threadpool(
                                            self.commands.scan_not_dispatched,
                                            scope,
                                            row["principal_id"],
                                            upload_id,
                                            attempt,
                                            started,
                                        )
                        if refused:
                            return await run_in_threadpool(
                                self.commands.finish,
                                request,
                                scope,
                                upload_id,
                                "complete_workspace_upload",
                                value,
                            )
                        authority_error = None
                        if row["scan_state"] == "terminal" and row["scan_observation"]["quiescent"]:
                            observation = ScanObservation(**row["scan_observation"])
                            terminal = True
                        else:
                            observation = await run_in_threadpool(
                                self.scanner.observe, intent, handle
                            )
                            try:
                                terminal = await run_in_threadpool(
                                    self.commands.scan_observed,
                                    request,
                                    scope,
                                    upload_id,
                                    observation,
                                    handle,
                                )
                            except HTTPException as error:
                                if error.status_code not in (401, 403, 404, 410):
                                    raise
                                authority_error = error
                                terminal = await run_in_threadpool(
                                    self.commands.scan_resource_observed,
                                    scope,
                                    row["principal_id"],
                                    upload_id,
                                    attempt,
                                    observation,
                                    handle,
                                )
                        if terminal and observation.quiescent:
                            cleanup = await run_in_threadpool(
                                self.scanner.cleanup, intent, handle, observation
                            )
                            with CancelScope(shield=True):
                                try:
                                    if authority_error is not None:
                                        raise authority_error
                                    settled = await run_in_threadpool(
                                        self.commands.scan_cleaned,
                                        request,
                                        scope,
                                        upload_id,
                                        cleanup,
                                    )
                                except HTTPException as error:
                                    if error.status_code not in (401, 403, 404, 410):
                                        raise
                                    settled = await run_in_threadpool(
                                        self.commands.scan_resource_cleaned,
                                        scope,
                                        row["principal_id"],
                                        upload_id,
                                        attempt,
                                        cleanup,
                                    )
                                    if settled:
                                        await run_in_threadpool(
                                            self.scanner.retire, intent, cleanup
                                        )
                                    raise
                                if settled:
                                    await run_in_threadpool(self.scanner.retire, intent, cleanup)
                        if authority_error is not None:
                            raise authority_error
                finally:
                    await self.release(
                        scope, row, transfer, transfer_worker, spool, local_quiescent
                    )
        return await run_in_threadpool(
            self.commands.finish, request, scope, upload_id, "complete_workspace_upload", value
        )

    def completion_preflight(self, request, scope, upload_id, value):
        with self.commands.locked(request, scope) as (store, key):
            row = store.upload(upload_id, lock=True)
            store.live(row)
            if type(value["bytes"]) is not int or any(
                value[f] != row["record"]["admitted_request"][f] for f in ("sha256", "bytes")
            ):
                fail(422)
            return self.commands.previous(
                store, request, key, "complete_workspace_upload", value
            ), row

    def check_download(self, request, scope, file_id, selected=None):
        with self.commands.locked(request, scope, write=False) as (store, _):
            row = store.sources([file_id])[file_id]
            # A committed flag alone is not a public reference.
            if not store.db.execute(
                "SELECT 1 FROM aep.workspace_revision_files WHERE tenant_id=%s AND application_project_id=%s AND cloud_workspace_id=%s AND file_id=%s AND artifact_id=%s LIMIT 1",
                (*scope, file_id, row["artifact_id"]),
            ).fetchone():
                fail(404)
            if selected is not None:
                _same_source(selected, row)
            return row

    async def read_specification_document(self, request, scope, file_id):
        """Use the existing verified transfer owner for one bounded Markdown document."""
        row = await run_in_threadpool(self.check_download, request, scope, file_id)
        if row["expected_bytes"] > 1048576:
            fail(413)
        if row["record"]["admitted_request"]["media_type"] != "text/markdown":
            fail(422)
        recovered = await self.recover(request, scope, row, download=True)
        if recovered is None:
            fail(503)
        spool, _verified, row, attempt, worker, quiescent = recovered
        try:
            content = await run_in_threadpool(spool.read, 0, row["expected_bytes"])
            if len(content) != row["expected_bytes"]:
                fail(503)
            await run_in_threadpool(self.check_download, request, scope, file_id, row)
            if attempt["deadline"] <= datetime.now(UTC):
                fail(410)
            return content
        finally:
            await self.release(scope, row, attempt, worker, spool, quiescent)

    async def download(self, request, tenant, project, workspace, file_id):
        scope = tenant, project, workspace
        row = await run_in_threadpool(self.check_download, request, scope, file_id)
        recovered = await self.recover(request, scope, row, download=True)
        if recovered is None:
            fail(503)
        spool, _verified, row, attempt, worker, quiescent = recovered

        async def stream():
            offset = 0
            while offset < row["expected_bytes"]:
                if attempt["deadline"] <= datetime.now(UTC):
                    return
                await run_in_threadpool(self.check_download, request, scope, file_id, row)
                if attempt["deadline"] <= datetime.now(UTC):
                    return
                content = spool.read(offset, IO_CHUNK_BYTES)
                if not content:
                    return
                offset += len(content)
                yield content

        async def cleanup():
            await self.release(scope, row, attempt, worker, spool, quiescent)

        filename = quote(row["record"]["admitted_request"]["display_name"], safe="")
        return DownloadResponse(
            stream(),
            deadline=attempt["deadline"],
            cleanup=cleanup,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename=download; filename*=UTF-8''"
                + filename,
                "Content-Length": str(row["expected_bytes"]),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
