"""Registered mTLS catalog chain, real SQL and HTTPS custody/provider fixtures.

Fixture setup owns identity grants, certificates, registration and designation.
Product owns staging, admission, boot, claim, custody GET, dispatch and completion.
Adversarial fixture changes are declared per test; no inference/activation proof.
"""

import asyncio
import base64
import copy
import json
import secrets
import socket
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient
from tests.fixtures.foundation import FixtureSecretCustody
from tests.fixtures.lifecycle_identity import Issuer
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material
from tests.integration.backend.test_credential_connections import observe_owned
from tests.integration.backend.test_model_catalog_admission import check
from tests.integration.backend.test_model_catalog_admission import database as database
from tests.integration.backend.test_model_catalog_transport import catalog, response, target
from tests.integration.backend.test_model_connection_drafts import grant, revoke
from tests.integration.backend.test_model_connection_drafts import protocol as protocol
from tests.integration.backend.test_model_connection_drafts import settings as model_settings
from tests.integration.backend.test_model_credentials import stage, submission
from tests.unit.test_model_credential_policy import startup

from ai_support import api
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.pool import DomainPool
from ai_support.deployment_control.registry import operate
from ai_support.domain import Domain
from ai_support.login_credentials import KubernetesRuntime
from ai_support.login_freshness import load_recovery_generation
from ai_support.model_connections.catalog_policy import load_catalog_approvals
from ai_support.model_connections.credential_policy import hash_document, load_approvals
from ai_support.model_gateway.catalog_startup import catalog_control_config, catalog_gateway
from ai_support.model_gateway.catalog_transport import CatalogObservation
from ai_support.model_gateway.client import GatewayClient
from ai_support.model_gateway.contracts import GatewayError
from ai_support.model_gateway.registry import designate_gateway

pytestmark = pytest.mark.local_network


@contextmanager
def listener(config):
    sock = socket.socket()
    server, thread = None, None
    try:
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        deadline = time.monotonic() + 5
        while not server.started:
            if time.monotonic() >= deadline or not thread.is_alive():
                raise RuntimeError("Private product listener failed to start")
            time.sleep(0.01)
        yield f"https://localhost:{sock.getsockname()[1]}"
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(12)
            assert not thread.is_alive()
        sock.close()
        assert sock.fileno() == -1


@contextmanager
def native_trial(
    protocol,
    tmp_path,
    provider_policy,
    key,
    *,
    lose_dispatch_reply=False,
    admit=True,
    max_pending_checks=1,
    additional_projects=0,
    policy_variants=(),
    control_max_models=None,
):
    tmp_path.chmod(0o700)
    projects = []
    for _ in range(additional_projects + 1):
        created = protocol.client.post(
            f"/v1/tenants/{protocol.tenant}/projects",
            json={"display_name": "Catalog gateway"},
            headers=protocol.headers(protocol.session),
        )
        assert created.status_code == 202
        project = created.json()["application_project_id"]
        grant(protocol, "model-administrator", project)
        grant(protocol, "credential-administrator", project)
        projects.append(project)
    projects.sort()
    project = projects[0]
    issuer = Issuer(tmp_path)
    server_cert = issuer.issue(server=True)
    certificate = issuer.issue()
    temporary = TemporaryDirectory(prefix="aep-catalog-custody-")
    directory = Path(temporary.name)
    directory.chmod(0o700)
    observe_owned("catalog-custody-created", directory=str(directory))
    pool, custody = None, None
    try:
        custody = FixtureSecretCustody(
            directory / "custody",
            ca_file=issuer.path,
            cert_file=server_cert[0],
            key_file=server_cert[1],
            model_staging=True,
        )
        custody.start()
        config = json.loads((protocol.directory / "server.json").read_text())["settings"]
        config["session_secret"] = base64.b64decode(config["session_secret"])
        config["kubernetes_runtime"] = custody.runtime_settings()["kubernetes_runtime"]
        config["kubernetes_runtime"]["api_origin"] = config["kubernetes_runtime"][
            "api_origin"
        ].replace("127.0.0.1", "localhost")
        deployment, staging = startup(protocol.tenant, project, protocol.origin)
        deployment["spec"]["services"][-1]["endpoint"] = provider_policy.endpoint.removesuffix(
            "models"
        )
        staging["deployment_profile_sha256"] = hash_document(deployment)
        approvals = {
            "schema_version": 1,
            "deployment_profile_sha256": hash_document(deployment),
            "ca_pem": provider_policy.ca_pem.decode("ascii"),
            "approvals": [
                {
                    "tenant_id": protocol.tenant,
                    "application_project_id": project,
                    "environment_id": "environment",
                    "provider_profile_id": "provider",
                    "model_service_binding_id": "model-staging",
                    "provider_project_id": "aiproject-fixture",
                    "deadline_seconds": 2,
                    "max_response_bytes": 10000,
                    "max_models": 100,
                    "max_pending_checks": max_pending_checks,
                }
            ],
        }
        # These are independent fixture startup approvals, fixed before either
        # product listener starts. They do not perform claim or delivery steps.
        staging_row, catalog_row = staging["approvals"][0], approvals["approvals"][0]
        staging["approvals"], approvals["approvals"] = [], []
        for selected_project in projects:
            for environment, provider in (("environment", "provider"), *policy_variants):
                selector = {
                    "application_project_id": selected_project,
                    "environment_id": environment,
                    "provider_profile_id": provider,
                }
                staging["approvals"].append({**copy.deepcopy(staging_row), **selector})
                approvals["approvals"].append({**copy.deepcopy(catalog_row), **selector})
        config.update(
            deployment_profile=deployment,
            model_credential_approvals=staging,
            model_catalog_approvals=approvals,
        )
        registry = ContractRegistry()
        control_approvals = copy.deepcopy(approvals)
        if control_max_models is not None:
            for row in control_approvals["approvals"]:
                row["max_models"] = control_max_models
        policy = load_catalog_approvals(
            control_approvals, deployment, registry, load_approvals(staging, deployment, registry)
        )
        database = protocol.database
        binding, url = database.bindings["application"], database.migration_urls["application_db"]
        pool = DomainPool(binding, database.runtime_urls["application_db"])
        pool.open()
        domain = Domain(
            pool,
            registry,
            config["session_secret"],
            protocol.session["contract_identity"],
            load_recovery_generation(Path(config["recovery_generation_file"])),
        )
        deployment_id, registration = uuid.uuid4().hex, uuid.uuid4().hex
        register = {
            "command_id": uuid.uuid4().hex,
            "registration_id": registration,
            "expected_revision": 0,
            "deployment_id": deployment_id,
            "environment_id": "environment",
            "service_role": "model-gateway",
            "instance_id": uuid.uuid4().hex,
            "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
        }
        operate(binding, url, "register", canonical_json(register), certificate[2])
        designate_gateway(
            binding,
            url,
            canonical_json(
                {
                    "operation_id": uuid.uuid4().hex,
                    "deployment_id": deployment_id,
                    "environment_id": "environment",
                    "registration_id": registration,
                    "expected_registration_revision": 1,
                    "expected_designation_revision": 0,
                }
            ),
        )
        control_config = catalog_control_config(
            binding=binding,
            migration_url=url,
            domain=domain,
            approvals=policy,
            deployment_id=deployment_id,
            environment_id="environment",
            host="127.0.0.1",
            port=0,
            certificate_file=server_cert[0],
            key_file=server_cert[1],
            ca_file=issuer.path,
        )
        product = control_config.loaded_app
        control_observations = []

        async def observed_control(scope, receive, send):
            if lose_dispatch_reply and scope.get("path") == (
                "/internal/v1/model-gateway/catalog/dispatch"
            ):

                async def discard(_event):
                    pass

                # Declared wire fault after the actual owner commits its marker.
                await product(scope, receive, discard)
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
                await send({"type": "http.response.body", "body": b""})
            else:
                await product(scope, receive, send)
            # Record only completed route names after the product call; this
            # observation neither changes commands nor performs a product step.
            control_observations.append(scope.get("path", "").rsplit("/", 1)[-1])

        control_config.loaded_app = observed_control
        with (
            listener(control_config) as origin,
            TestClient(
                api.create_app(config, cancel_event=threading.Event()),
                base_url=protocol.origin,
                follow_redirects=False,
            ) as client,
        ):
            client.cookies.update(protocol.client.cookies)
            session = client.get("/v1/session", params={"application_project_id": project}).json()
            value = model_settings()
            value.update(environment_id="environment", provider_profile_id="provider")
            created = client.post(
                f"/v1/tenants/{protocol.tenant}/projects/{project}/model-connections",
                json={"settings": value},
                headers=protocol.headers(session),
            )
            assert created.status_code == 201
            trial = SimpleNamespace(
                protocol=protocol,
                project=project,
                client=client,
                session=session,
                record=created.json(),
                path=created.headers["location"],
                custody=custody,
                projects=tuple(projects),
                control_observations=control_observations,
                # Detached original fixture inputs for subprocess consumers.
                # Copying them neither grants a boot nor performs delivery.
                deployment_document=copy.deepcopy(deployment),
                staging_document=copy.deepcopy(staging),
                catalog_document=copy.deepcopy(approvals),
                control_catalog_document=copy.deepcopy(control_approvals),
            )
            material = submission(trial)
            material["secret_value"] = key
            staged = stage(trial, value=material, headers=protocol.headers(session))
            material.clear()
            assert staged.status_code == 202 and staged.json()["state"] == "succeeded"
            trial.staged = staged.json()
            trial.response = check(trial) if admit else None
            if admit:
                assert trial.response.status_code == 202
            trial.gateway_inputs = {
                "control_origin": origin,
                "certificate_file": certificate[0],
                "key_file": certificate[1],
                "ca_file": issuer.path,
                "custody_runtime": KubernetesRuntime(**config["kubernetes_runtime"]),
                "approvals": policy,
                "deployment_id": deployment_id,
                "environment_id": "environment",
                "registration_id": registration,
                "expected_designation_revision": 1,
                "expected_boot_epoch": 0,
            }
            if admit:
                trial.execute_inputs = {
                    "tenant_id": protocol.tenant,
                    "application_project_id": project,
                    "operation_id": trial.response.json()["operation_id"],
                }
            trial.issuer = issuer
            yield trial
    finally:
        if pool is not None:
            pool.close()
        if custody is not None:
            custody.close()
            if custody.cleanup_observation() is not None:
                assert custody.cleanup_observation()["quiescent"]
        temporary.cleanup()
        assert not directory.exists()
        observe_owned("catalog-custody-absent", directory=str(directory))


def journal(trial):
    return trial.protocol.database.observe(
        "SELECT c.state,c.finished,q.dispatched_at IS NOT NULL,q.completion "
        "FROM aep.model_catalog_checks c JOIN aep.model_catalog_claims q "
        "USING(tenant_id,application_project_id,operation_id) WHERE c.tenant_id=%s",
        (trial.protocol.tenant,),
    )


def test_actual_registered_boot_custody_dispatch_completion_and_no_replay(
    protocol, tmp_path, caplog
):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                before = trial.client.get(trial.path).json()
                async with catalog_gateway(**trial.gateway_inputs) as gateway:
                    result = await gateway.execute(**trial.execute_inputs)
                    assert result["state"] == "succeeded"
                    assert result["catalog_observation"]["model_ids"] == ["provider/model"]
                    assert result["catalog_observation"]["credential_access"] == "unverified"
                    with pytest.raises(GatewayError):
                        await gateway.execute(**trial.execute_inputs)
                assert calls == [("GET", "/v1/models", True)]
                assert journal(trial) == [("succeeded", True, True, result["catalog_observation"])]
                assert trial.client.get(trial.response.headers["location"]).json() == result
                assert trial.client.get(trial.path).json() == before
                assert len(trial.custody.model_metadata()) == 1
                assert key not in json.dumps(result) and key not in caplog.text

    asyncio.run(run())


@pytest.mark.parametrize("role", ["model-administrator", "credential-administrator"])
def test_revocation_after_real_custody_get_prevents_dispatch(protocol, tmp_path, role):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                original = trial.custody._model_response

                def revoke_after_lookup(request):
                    result = original(request)
                    if request.command == "GET":
                        revoke(protocol, role)
                    return result

                trial.custody._model_response = revoke_after_lookup
                async with catalog_gateway(**trial.gateway_inputs) as gateway:
                    with pytest.raises(GatewayError):
                        await gateway.execute(**trial.execute_inputs)
                assert not calls
                assert journal(trial) == [("held", False, False, None)]

    asyncio.run(run())


def test_uncertain_provider_reply_retains_slot_and_never_resends(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(b"{")) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                async with catalog_gateway(**trial.gateway_inputs) as gateway:
                    result = await gateway.execute(**trial.execute_inputs)
                    assert result["state"] == "reconciliation_required"
                    with pytest.raises(GatewayError):
                        await gateway.execute(**trial.execute_inputs)
                assert calls == [("GET", "/v1/models", True)]
                assert journal(trial) == [("uncertain", False, True, result["catalog_observation"])]
                assert check(trial).status_code == 409

    asyncio.run(run())


def selectors(gateway, trial):
    return gateway._command(
        trial.protocol.tenant, trial.project, trial.execute_inputs["operation_id"]
    )


def test_dispatch_permission_is_once_and_completion_is_exact(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                async with catalog_gateway(**trial.gateway_inputs) as gateway:
                    command = selectors(gateway, trial)
                    claim = await gateway._call("claim", command)
                    assert await gateway._call("claim", command) == claim
                    command["claim_id"] = claim["claim_id"]
                    decisions = await asyncio.gather(
                        gateway._call("dispatch", command), gateway._call("dispatch", command)
                    )
                    assert sorted(row["send_permitted"] for row in decisions) == [False, True]
                    oversized = CatalogObservation(
                        "observed", 1, 200, tuple(f"model-{n}" for n in range(101))
                    ).record()
                    with pytest.raises(GatewayError):
                        await gateway._call("complete", {**command, "observation": oversized})
                    assert journal(trial) == [("dispatched", False, True, None)]
                    observation = CatalogObservation("not_sent", 0, None).record()
                    complete = {**command, "observation": observation}
                    result = await gateway._call("complete", complete)
                    counts = protocol.database.observe(
                        "SELECT count(*) FROM aep.model_credential_audit WHERE tenant_id=%s",
                        (protocol.tenant,),
                    )
                    assert await gateway._call("complete", complete) == result
                    assert (
                        protocol.database.observe(
                            "SELECT count(*) FROM aep.model_credential_audit WHERE tenant_id=%s",
                            (protocol.tenant,),
                        )
                        == counts
                    )
                    complete["observation"] = CatalogObservation("unknown", 1, None).record()
                    with pytest.raises(GatewayError):
                        await gateway._call("complete", complete)
                assert journal(trial) == [("failed", True, True, observation)]
                assert not calls

    asyncio.run(run())


def test_lost_dispatch_reply_cannot_send_or_recover_permission(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key, lose_dispatch_reply=True) as trial:
                async with catalog_gateway(**trial.gateway_inputs) as gateway:
                    with pytest.raises(GatewayError):
                        await gateway.execute(**trial.execute_inputs)
                    with pytest.raises(GatewayError):
                        await gateway.execute(**trial.execute_inputs)
                assert journal(trial) == [("dispatched", False, True, None)]
                assert not calls and check(trial).status_code == 409

    asyncio.run(run())


def test_new_boot_fences_old_sender_and_cannot_adopt_held_claim(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                async with catalog_gateway(**trial.gateway_inputs) as old:
                    command = selectors(old, trial)
                    claim = await old._call("claim", command)
                    command["claim_id"] = claim["claim_id"]
                    async with catalog_gateway(
                        **{**trial.gateway_inputs, "expected_boot_epoch": 1}
                    ) as new:
                        with pytest.raises(GatewayError):
                            await old._call("dispatch", command)
                        with pytest.raises(GatewayError):
                            await new.execute(**trial.execute_inputs)
                assert journal(trial) == [("held", False, False, None)]
                assert not calls

    asyncio.run(run())


def test_unknown_mtls_leaf_cannot_claim_even_with_actual_boot_selectors(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                async with catalog_gateway(**trial.gateway_inputs) as gateway:
                    leaf = trial.issuer.issue()
                    with (
                        GatewayClient(
                            origin=trial.gateway_inputs["control_origin"],
                            certificate_file=leaf[0],
                            key_file=leaf[1],
                            ca_file=trial.issuer.path,
                        ) as unknown,
                        pytest.raises(GatewayError),
                    ):
                        await asyncio.to_thread(
                            unknown.catalog,
                            "claim",
                            canonical_json(selectors(gateway, trial)),
                            registry=gateway.registry,
                        )
                assert journal(trial) == [] and not calls

    asyncio.run(run())


def test_replaced_secret_uid_does_not_dispatch(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                path, (name, _uid, material) = next(iter(trial.custody._model_secrets.items()))
                # Declared adversarial custody replacement; product sees a real
                # authenticated GET whose UID differs from its original receipt.
                trial.custody._model_secrets[path] = (name, uuid.uuid4().hex, material)
                async with catalog_gateway(**trial.gateway_inputs) as gateway:
                    with pytest.raises(GatewayError):
                        await gateway.execute(**trial.execute_inputs)
                assert journal(trial) == [("held", False, False, None)]
                assert not calls

    asyncio.run(run())
