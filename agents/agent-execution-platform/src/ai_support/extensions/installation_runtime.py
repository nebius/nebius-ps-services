"""Explicit structure validation and qualification with joined physical ownership."""

from __future__ import annotations

from contextlib import suppress

from anyio import CancelScope
from fastapi import HTTPException, Request

from ai_support.domain import fail, identifier
from ai_support.extensions.installation_store import InstallationStore
from ai_support.extensions.installation_types import (
    MANIFEST_BYTES,
    PackageObservation,
    identity,
    manifest_input,
    revision,
)
from ai_support.extensions.qualification_store import QualificationStore
from ai_support.extensions.qualification_types import QualificationObservation
from ai_support.extensions.upload_calls import Calls
from ai_support.extensions.upload_types import UploadIntent
from ai_support.upload_spool import Spool


class ExtensionInstallations:
    def __init__(self, domain, origin, uploads):
        self.store = InstallationStore(
            domain, origin, uploads.store.configuration if uploads else {}
        )
        self.qualification = QualificationStore(
            domain, origin, uploads.store.configuration if uploads else {}
        )
        self.storage = uploads.storage if uploads else None
        # Keep exact spools alive when a child has not been reaped. The existing
        # custody owner, not a deadline or a retry request, establishes quiet.
        self.held = {}

    async def finish(self, store, calls, request, scope, work, observation, error):
        """A lost terminal COMMIT reply permits observation only."""
        try:
            if observation is None:
                await calls.run(
                    store.settle_failure,
                    scope,
                    work,
                    denied=isinstance(error, HTTPException)
                    and error.status_code in {401, 403, 404},
                )
            else:
                try:
                    await calls.run(store.settle, request, scope, work, observation)
                except HTTPException as denied:
                    if denied.status_code not in {401, 403, 404}:
                        raise
                    await calls.run(store.settle_failure, scope, work, denied=True)
            return True
        except Exception:
            try:
                return await calls.run(store.observed_terminal, scope, work) is not None
            except Exception:
                return False

    async def validate(self, request, scope, installation_id, value):
        return await self.inspect(request, scope, installation_id, value, test=False)

    async def test(self, request, scope, installation_id, value):
        return await self.inspect(request, scope, installation_id, value, test=True)

    async def inspect(self, request, scope, installation_id, value, *, test):
        store = self.qualification if test else self.store
        admit = store.admit_test if test else store.admit_validation
        inspect = self.storage.qualify_package if test else self.storage.inspect_package
        observation_type = QualificationObservation if test else PackageObservation
        calls, worker = Calls(), identifier()
        try:
            result, work = await calls.run(admit, request, scope, installation_id, value, worker)
        except HTTPException:
            calls.check()
            raise
        except Exception:
            # This attempt may have committed. Reconcile its original worker;
            # never retry admission with a new claim or dispatch another owner.
            observed = await calls.run(
                store.observed_admission, request, scope, installation_id, value, worker
            )
            if observed is None:
                calls.check()
                fail(503)
            result, work = observed
        if work is None:
            calls.check()
            return result
        spool, quiet, observation, error = None, True, None, None
        settled = False
        try:
            calls.check()
            spool = Spool(MANIFEST_BYTES)
            await calls.run(store.spooled, request, scope, work, spool.binding())
            calls.check()
            await calls.run(spool.write, work["manifest_bytes"])
            sealed = await calls.run(
                spool.seal, work["manifest_digest"], len(work["manifest_bytes"])
            )
            calls.check()
            if test:
                await calls.run(store.dispatch, request, scope, work)
                calls.check()
            quiet = False
            observation = await calls.run(
                inspect,
                UploadIntent(**work["row"]["intent"]),
                work["deadline"],
                manifest=sealed,
                version=work["row"]["version"],
            )
            if type(observation) is not observation_type:
                observation = None
                fail(503)
            quiet = observation.local_quiescent
        except BaseException as caught:
            error = caught
        finally:
            with CancelScope(shield=True):
                settled = await self.finish(store, calls, request, scope, work, observation, error)
                cleaned = spool is None
                if spool is not None and quiet:
                    try:
                        cleaned = spool.cleanup()
                    except OSError:
                        cleaned = False
                released = False
                if settled and quiet and cleaned:
                    try:
                        released = await calls.run(
                            store.release, scope, work, cleaned=True, quiescent=True
                        )
                    except Exception:
                        with suppress(Exception):
                            released = await calls.run(store.observed_release, scope, work)
                if not released and (not quiet or not cleaned):
                    # Physical owners retain compact cleanup identities only.
                    # Clean SQL uncertainty remains in its durable claim; it
                    # must not retain manifests after capacity may be released.
                    retained = {
                        key: val
                        for key, val in work.items()
                        if key not in {"manifest_bytes", "row"}
                    }
                    retained["row"] = {
                        key: work["row"][key]
                        for key in ("artifact_id", "version")
                        if key in work["row"]
                    }
                    self.held[worker] = (
                        scope,
                        retained,
                        spool if not cleaned else None,
                        quiet,
                        store,
                    )
        calls.check()
        if error is not None:
            raise error
        if not settled:
            fail(503)
        return result

    def close(self, *, quiescent):
        """Called after the shared SDK child owner has attempted exact reaping."""
        for worker, (scope, work, spool, quiet, store) in tuple(self.held.items()):
            if not quiet and not quiescent:
                continue
            try:
                cleaned = spool is None or spool.cleanup()
                if cleaned:
                    self.held[worker] = (scope, work, None, True, store)
                if (
                    cleaned
                    and store.observed_terminal(scope, work) is not None
                    and store.release(scope, work, cleaned=True, quiescent=True)
                ):
                    del self.held[worker]
            except Exception:
                continue
        return not self.held


def install_routes(app, domain, installations, *, body, query, output, admitted_response):
    async def mutate(request, tenant_id, project=None, installation_id=None, action="install"):
        scope = (tenant_id, project)
        calls = Calls()
        await calls.run(installations.store.authorize, request, scope, action)
        calls.check()
        if installations.storage is None:
            fail(503)
        query(request)
        if installation_id is not None:
            identity(installation_id)
        if action == "install":
            value = await body(
                request,
                "FoundationInstallRequest" if project is None else "ExtensionInstallRequest",
                limit=2 * MANIFEST_BYTES,
            )
            raw, digest = manifest_input(value, scope)
            result = await calls.run(
                installations.store.install, request, scope, value, raw, digest
            )
        else:
            value = await body(
                request,
                "ExtensionRevisionCommand" if action == "test" else "ExtensionLifecycleCommand",
            )
            revision(value["expected_revision"])
            if action == "validate":
                result = await installations.validate(request, scope, installation_id, value)
            elif action == "test":
                revision(value["policy_revision"])
                result = await installations.test(request, scope, installation_id, value)
            else:
                result = await calls.run(
                    installations.store.lifecycle, request, scope, installation_id, action, value
                )
        calls.check()
        domain.registry.validate("ExtensionInstallation", result[1])
        return admitted_response(result)

    async def read(request, tenant_id, project=None, installation_id=None, *, scope_only=False):
        query(request, () if installation_id is not None or scope_only else ("limit", "cursor"))
        if installation_id is not None:
            identity(installation_id)
        calls = Calls()
        value = await calls.run(
            installations.store.read,
            request,
            (tenant_id, project),
            installation_id,
            scope_only=scope_only,
        )
        calls.check()
        return output(
            "ExtensionScopeView"
            if scope_only
            else "ExtensionInstallation"
            if installation_id is not None
            else "ExtensionInstallationPage",
            value,
        )

    async def evidence(request, scope, installation_id, evidence_id):
        query(request)
        identity(installation_id)
        identity(evidence_id)
        calls = Calls()
        value = await calls.run(
            installations.qualification.evidence, request, scope, installation_id, evidence_id
        )
        calls.check()
        return output("ExtensionQualificationEvidence", value)

    @app.get("/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/scope")
    async def project_scope(request: Request, tenant_id: str, application_project_id: str):
        return await read(request, tenant_id, application_project_id, scope_only=True)

    @app.get("/v1/tenants/{tenant_id}/foundation/scope")
    async def tenant_scope(request: Request, tenant_id: str):
        return await read(request, tenant_id, scope_only=True)

    @app.get("/v1/tenants/{tenant_id}/projects/{application_project_id}/tools")
    async def project_list(request: Request, tenant_id: str, application_project_id: str):
        return await read(request, tenant_id, application_project_id)

    @app.get("/v1/tenants/{tenant_id}/foundation")
    async def tenant_list(request: Request, tenant_id: str):
        return await read(request, tenant_id)

    @app.get("/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/{id}")
    async def project_detail(
        request: Request, tenant_id: str, application_project_id: str, id: str
    ):
        return await read(request, tenant_id, application_project_id, id)

    @app.get("/v1/tenants/{tenant_id}/foundation/{id}")
    async def tenant_detail(request: Request, tenant_id: str, id: str):
        return await read(request, tenant_id, installation_id=id)

    @app.post("/v1/tenants/{tenant_id}/projects/{application_project_id}/tools")
    async def project_install(request: Request, tenant_id: str, application_project_id: str):
        return await mutate(request, tenant_id, application_project_id)

    @app.post("/v1/tenants/{tenant_id}/foundation")
    async def tenant_install(request: Request, tenant_id: str):
        return await mutate(request, tenant_id)

    @app.post("/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/{id}/validate")
    async def project_validate(
        request: Request, tenant_id: str, application_project_id: str, id: str
    ):
        return await mutate(request, tenant_id, application_project_id, id, "validate")

    @app.post("/v1/tenants/{tenant_id}/foundation/{id}/validate")
    async def tenant_validate(request: Request, tenant_id: str, id: str):
        return await mutate(request, tenant_id, installation_id=id, action="validate")

    @app.post(
        "/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/{id}/test",
        operation_id="test_project_extension",
    )
    async def project_test(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await mutate(request, tenant_id, application_project_id, id, "test")

    @app.post("/v1/tenants/{tenant_id}/foundation/{id}/test", operation_id="test_tenant_extension")
    async def tenant_test(request: Request, tenant_id: str, id: str):
        return await mutate(request, tenant_id, installation_id=id, action="test")

    @app.get(
        "/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/{id}/evidence/{evidence_id}",
        operation_id="get_project_extension_qualification_evidence",
    )
    async def project_evidence(
        request: Request, tenant_id: str, application_project_id: str, id: str, evidence_id: str
    ):
        return await evidence(request, (tenant_id, application_project_id), id, evidence_id)

    @app.get(
        "/v1/tenants/{tenant_id}/foundation/{id}/evidence/{evidence_id}",
        operation_id="get_tenant_extension_qualification_evidence",
    )
    async def tenant_evidence(request: Request, tenant_id: str, id: str, evidence_id: str):
        return await evidence(request, (tenant_id, None), id, evidence_id)

    @app.post("/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/{id}/disable")
    async def project_disable(
        request: Request, tenant_id: str, application_project_id: str, id: str
    ):
        return await mutate(request, tenant_id, application_project_id, id, "disable")

    @app.post("/v1/tenants/{tenant_id}/foundation/{id}/disable")
    async def tenant_disable(request: Request, tenant_id: str, id: str):
        return await mutate(request, tenant_id, installation_id=id, action="disable")

    @app.post("/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/{id}/remove")
    async def project_remove(
        request: Request, tenant_id: str, application_project_id: str, id: str
    ):
        return await mutate(request, tenant_id, application_project_id, id, "remove")

    @app.post("/v1/tenants/{tenant_id}/foundation/{id}/remove")
    async def tenant_remove(request: Request, tenant_id: str, id: str):
        return await mutate(request, tenant_id, installation_id=id, action="remove")
