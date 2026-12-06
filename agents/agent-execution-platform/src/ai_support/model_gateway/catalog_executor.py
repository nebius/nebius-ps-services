"""C20 executes one admitted catalog observation, with no database credentials.

Restart, duplicate delivery and ambiguous control replies never retry a provider
send. A fresh explicit admission is separate from metadata-only reconciliation.
"""

from __future__ import annotations

import asyncio
import math
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control.inputs import identity
from ai_support.model_connections.catalog_policy import CatalogApprovals
from ai_support.model_connections.credential_custody import CustodyUncertain, ModelCredentialCustody

from .app import _owned_call
from .catalog_contracts import MAX_CATALOG_DISCOVERY_ITEMS
from .catalog_transport import CatalogObservation, observe_catalog
from .client import GatewayClient
from .contracts import GatewayError, require, revision


def worker_inputs(stop_event, poll_interval_seconds):
    """Reject invalid local lifecycle inputs before boot or discovery effects."""
    require(type(stop_event) is asyncio.Event)
    require(
        type(poll_interval_seconds) in {int, float}
        and math.isfinite(poll_interval_seconds)
        and 0.05 <= poll_interval_seconds <= 30
    )


class CatalogExecutor:
    """Constructed from independent startup policy and an actual boot receipt."""

    def __init__(
        self,
        *,
        client,
        custody,
        approvals,
        registry,
        deployment_id,
        environment_id,
        registration_id,
        designation_revision,
        boot_epoch,
        boot_id,
    ):
        require(type(client) is GatewayClient and type(custody) is ModelCredentialCustody)
        require(type(approvals) is CatalogApprovals and type(registry) is ContractRegistry)
        self.client, self.custody, self.approvals, self.registry = (
            client,
            custody,
            approvals,
            registry,
        )
        self.deployment, self.environment = identity(deployment_id), identity(environment_id)
        self.registration = identity(registration_id)
        self.designation, self.epoch = revision(designation_revision), revision(boot_epoch)
        self.boot = identity(boot_id)
        self._lock = asyncio.Lock()
        self._running = False

    async def _call(self, action, value):
        # The bounded synchronous control client is joined before cancellation
        # escapes, so a second executor cannot race an abandoned control writer.
        def request():
            return self.client.catalog(action, canonical_json(value), registry=self.registry)

        raw = await _owned_call(request)
        return strict_json(raw, max_bytes=524288)

    def _scope_command(self, tenant, project):
        return {
            "tenant_id": identity(tenant),
            "application_project_id": identity(project),
            "expected_designation_revision": self.designation,
            "boot_epoch": self.epoch,
            "boot_id": self.boot,
        }

    def _command(self, tenant, project, operation):
        return {**self._scope_command(tenant, project), "catalog_operation_id": identity(operation)}

    def _claim(self, value, command):
        require(
            type(value) is dict
            and set(value)
            == {
                "claim_id",
                "tenant_id",
                "application_project_id",
                "catalog_operation_id",
                "deployment_id",
                "environment_id",
                "gateway",
                "policy",
                "policy_sha256",
                "expires_at",
                "credential",
            }
        )
        identity(value["claim_id"])
        require(
            all(
                value[name] == command[name]
                for name in ("tenant_id", "application_project_id", "catalog_operation_id")
            )
        )
        gateway = value["gateway"]
        require(
            type(gateway) is dict
            and set(gateway)
            == {
                "registration_id",
                "registration_revision",
                "designation_revision",
                "boot_epoch",
                "boot_id",
            }
        )
        revision(gateway["registration_revision"])
        require(
            value["deployment_id"] == self.deployment
            and value["environment_id"] == self.environment
            and gateway["registration_id"] == self.registration
            and gateway["designation_revision"] == self.designation
            and gateway["boot_epoch"] == self.epoch
            and gateway["boot_id"] == self.boot
        )
        policy = value["policy"]
        approval = self.approvals.resolve(
            command["tenant_id"],
            command["application_project_id"],
            {
                "environment_id": self.environment,
                "provider_profile_id": policy["selector"]["provider_profile_id"],
            },
        )
        require(approval.record == policy and approval.digest == value["policy_sha256"])
        expires = datetime.fromisoformat(value["expires_at"])
        require(expires.tzinfo is not None and datetime.now(UTC) < expires)
        credential = value["credential"]
        require(
            type(credential) is dict
            and set(credential) == {"operation_id", "generation", "secret_location", "context"}
        )
        identity(credential["operation_id"])
        revision(credential["generation"])
        require(
            type(credential["context"]) is dict
            and set(credential["context"]) == {"nonce", "custody"}
        )
        return approval, expires

    async def execute(self, *, tenant_id, application_project_id, operation_id):
        """No automatic recovery or resend; explicit status is a separate path."""
        async with self._lock:
            command = self._command(tenant_id, application_project_id, operation_id)
            claim = await self._call("claim", command)
            approval, expires = self._claim(claim, command)
            command = {**command, "claim_id": claim["claim_id"]}
            # Until the one-use dispatch response is positively received, no
            # upstream request is authorized. Failure retains the original claim.
            async with self.custody.observe(claim["credential"]) as observed:
                require(
                    observed is not None and observed[0] == claim["credential"]["secret_location"]
                )
                require(datetime.now(UTC) < expires)
                decision = await self._call("dispatch", command)
                require(type(decision) is dict and set(decision) == {"claim_id", "send_permitted"})
                require(
                    decision["claim_id"] == claim["claim_id"] and decision["send_permitted"] is True
                )
                # Time can expire while receiving a successful decision. Record
                # a truthful no-send result; never extend the absolute grant.
                if (
                    datetime.now(UTC) + timedelta(seconds=approval.transport.deadline_seconds)
                    >= expires
                ):
                    observation = CatalogObservation("not_sent", 0, None)
                else:
                    observation = await observe_catalog(approval.transport, observed[1])
            # Custody and transport have released material/closed their sockets.
            result = await self._call("complete", {**command, "observation": observation.record()})
            self._result(result, command)
            require(
                result["catalog_source_operation_id"] == claim["credential"]["operation_id"]
                and result["staged_credential_generation"] == claim["credential"]["generation"]
            )
            return result

    def _result(self, result, command):
        self.registry.validate("ModelConnectionOperation", result)
        require(
            result["kind"] == "catalog_check"
            and result["owner_scope"] == "project"
            and result["tenant_id"] == command["tenant_id"]
            and result["application_project_id"] == command["application_project_id"]
            and result["operation_id"] == command["catalog_operation_id"]
        )

    async def status(self, *, tenant_id, application_project_id, operation_id, claim_id):
        value = {
            **self._command(tenant_id, application_project_id, operation_id),
            "claim_id": identity(claim_id),
        }
        result = await self._call("status", value)
        self._result(result, value)
        return result

    async def discover(self, *, tenant_id, application_project_id, after_operation_id=None):
        """One bounded selector page; discovery supplies no dispatch authority."""
        command = self._scope_command(tenant_id, application_project_id)
        command["after_operation_id"] = (
            None if after_operation_id is None else identity(after_operation_id)
        )
        result = await self._call("discover", command)
        require(
            type(result) is dict
            and set(result)
            == {"tenant_id", "application_project_id", "after_operation_id", "operation_ids"}
        )
        require(
            all(
                result[name] == command[name]
                for name in ("tenant_id", "application_project_id", "after_operation_id")
            )
        )
        items = result["operation_ids"]
        require(type(items) is list and len(items) <= MAX_CATALOG_DISCOVERY_ITEMS)
        for item in items:
            identity(item)
        require(items == sorted(set(items)))
        require(after_operation_id is None or all(item > after_operation_id for item in items))
        return items

    async def run(self, *, stop_event, poll_interval_seconds=1.0):
        """Rotate approved scopes; join each operation and never adopt old claims."""
        worker_inputs(stop_event, poll_interval_seconds)
        require(not self._running)
        scopes = self.approvals.approved_scopes(self.environment)
        require(bool(scopes))
        cursors = dict.fromkeys(scopes)
        self._running = True
        try:
            while not stop_event.is_set():
                for tenant, project in scopes:
                    if stop_event.is_set():
                        return
                    # Discovery failures stop this boot's worker. Never mint a
                    # replacement boot or suppress malformed/foreign pages.
                    items = await self.discover(
                        tenant_id=tenant,
                        application_project_id=project,
                        after_operation_id=cursors[(tenant, project)],
                    )
                    cursors[(tenant, project)] = items[-1] if items else None
                    for operation in items:
                        if stop_event.is_set():
                            return
                        try:
                            await self.execute(
                                tenant_id=tenant,
                                application_project_id=project,
                                operation_id=operation,
                            )
                        except (GatewayError, CustodyUncertain):
                            # Refusal or ambiguous control response conveys no
                            # retry authority. Held/dispatched rows are absent
                            # from future discovery, even after another boot.
                            continue
                    with suppress(TimeoutError):
                        await asyncio.wait_for(stop_event.wait(), poll_interval_seconds)
        finally:
            self._running = False
