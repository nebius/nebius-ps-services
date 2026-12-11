"""Concrete catalog composition for protected C10 and database-free C20.

Deployment supplies independent policy, trust, custody and exact boot-CAS inputs.
These constructors do not issue registrations, select designations, publish
configuration or claim an executing inference runtime.
"""

from contextlib import asynccontextmanager

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control.transport import private_config
from ai_support.domain import identifier
from ai_support.login_credentials import KubernetesCredentialResolver, KubernetesRuntime
from ai_support.model_connections.catalog_policy import CatalogApprovals
from ai_support.model_connections.credential_custody import ModelCredentialCustody

from .app import GatewayApplication, _owned_call
from .catalog_executor import CatalogExecutor, worker_inputs
from .client import GatewayClient
from .contracts import require, revision
from .registry import GatewayControl


def catalog_control_config(
    *,
    binding,
    migration_url,
    domain,
    approvals,
    deployment_id,
    environment_id,
    host,
    port,
    certificate_file,
    key_file,
    ca_file,
):
    """Build the actual private transport and concrete protected database owner."""
    require(type(approvals) is CatalogApprovals)
    control = GatewayControl(
        binding,
        migration_url,
        deployment_id,
        environment_id,
        domain=domain,
        catalog_approvals=approvals,
    )
    return private_config(
        GatewayApplication(control),
        host=host,
        port=port,
        certificate_file=certificate_file,
        key_file=key_file,
        ca_file=ca_file,
    )


@asynccontextmanager
async def catalog_gateway(
    *,
    control_origin,
    certificate_file,
    key_file,
    ca_file,
    custody_runtime,
    approvals,
    deployment_id,
    environment_id,
    registration_id,
    expected_designation_revision,
    expected_boot_epoch,
):
    """Boot one registered C20 instance; never accept a caller-constructed receipt."""
    require(type(custody_runtime) is KubernetesRuntime and type(approvals) is CatalogApprovals)
    revision(expected_designation_revision)
    revision(expected_boot_epoch, zero=True)
    registry = ContractRegistry()
    command = {
        "operation_id": identifier(),
        "boot_id": identifier(),
        "expected_designation_revision": expected_designation_revision,
        "expected_boot_epoch": expected_boot_epoch,
    }
    with GatewayClient(
        origin=control_origin, certificate_file=certificate_file, key_file=key_file, ca_file=ca_file
    ) as client:
        raw = await _owned_call(client.request, "boot", canonical_json(command))
        receipt = strict_json(raw)
        require(
            type(receipt) is dict
            and set(receipt)
            == {
                "operation_id",
                "deployment_id",
                "environment_id",
                "registration_id",
                "registration_revision",
                "designation_revision",
                "boot_epoch",
                "boot_id",
                "recorded_at",
            }
        )
        require(
            receipt["operation_id"] == command["operation_id"]
            and receipt["boot_id"] == command["boot_id"]
            and receipt["deployment_id"] == deployment_id
            and receipt["environment_id"] == environment_id
            and receipt["registration_id"] == registration_id
            and receipt["designation_revision"] == expected_designation_revision
            and receipt["boot_epoch"] == expected_boot_epoch + 1
        )
        revision(receipt["registration_revision"])
        resolver = KubernetesCredentialResolver(custody_runtime)
        try:
            yield CatalogExecutor(
                client=client,
                custody=ModelCredentialCustody(resolver),
                approvals=approvals,
                registry=registry,
                deployment_id=deployment_id,
                environment_id=environment_id,
                registration_id=registration_id,
                designation_revision=receipt["designation_revision"],
                boot_epoch=receipt["boot_epoch"],
                boot_id=receipt["boot_id"],
            )
        finally:
            await resolver.close()


async def run_catalog_gateway(*, stop_event, poll_interval_seconds=1.0, **gateway_inputs):
    """Own actual boot, continuing pickup and joined shutdown of one C20 worker."""
    worker_inputs(stop_event, poll_interval_seconds)
    if stop_event.is_set():
        return
    async with catalog_gateway(**gateway_inputs) as executor:
        await executor.run(stop_event=stop_event, poll_interval_seconds=poll_interval_seconds)
