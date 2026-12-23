"""Automatic catalog delivery through the actual registered control and gateway.

Fixture setup selects approvals, grants, TLS identities and provider behavior.
Product owns boot, API admission, discovery, claim, custody, dispatch and result.
Observers read SQL or completed route names; they never invoke the executor.
"""

import asyncio
import json
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material
from tests.integration.backend.test_model_catalog_admission import check
from tests.integration.backend.test_model_catalog_gateway import database as database
from tests.integration.backend.test_model_catalog_gateway import journal, native_trial
from tests.integration.backend.test_model_catalog_gateway import protocol as protocol
from tests.integration.backend.test_model_catalog_transport import catalog, response, target
from tests.integration.backend.test_model_connection_drafts import settings as model_settings
from tests.integration.backend.test_model_credentials import stage, submission

from ai_support.contracts import canonical_json
from ai_support.model_gateway.catalog_startup import catalog_gateway, run_catalog_gateway
from ai_support.model_gateway.client import GatewayClient
from ai_support.model_gateway.contracts import GatewayError

pytestmark = pytest.mark.local_network


async def eventually(predicate, *, worker=None, timeout=15):
    deadline = time.monotonic() + timeout
    while not predicate():
        if worker is not None and worker.done():
            worker.result()
            raise AssertionError("Catalog worker stopped before the expected observation")
        if time.monotonic() >= deadline:
            raise AssertionError("Catalog delivery observation did not arrive")
        await asyncio.sleep(0.01)


@asynccontextmanager
async def running_worker(trial):
    stop = asyncio.Event()
    worker = asyncio.create_task(
        run_catalog_gateway(stop_event=stop, poll_interval_seconds=0.05, **trial.gateway_inputs)
    )
    try:
        yield worker, stop
    finally:
        stop.set()
        await asyncio.wait_for(worker, 20)
        assert worker.done()


def states(trial):
    return {
        row[0]: row[1:]
        for row in trial.protocol.database.observe(
            "SELECT operation_id,application_project_id,state,finished "
            "FROM aep.model_catalog_checks WHERE tenant_id=%s",
            (trial.protocol.tenant,),
        )
    }


def staged_candidate(trial, key, *, project=None, environment="environment", provider="provider"):
    project = trial.project if project is None else project
    session = trial.client.get("/v1/session", params={"application_project_id": project}).json()
    settings = model_settings()
    settings.update(environment_id=environment, provider_profile_id=provider)
    created = trial.client.post(
        f"/v1/tenants/{trial.protocol.tenant}/projects/{project}/model-connections",
        json={"settings": settings},
        headers=trial.protocol.headers(session),
    )
    assert created.status_code == 201
    result = SimpleNamespace(
        protocol=trial.protocol,
        project=project,
        client=trial.client,
        session=session,
        record=created.json(),
        path=created.headers["location"],
    )
    material = submission(result)
    material["secret_value"] = key
    staged = stage(result, value=material, headers=trial.protocol.headers(session))
    material.clear()
    assert staged.status_code == 202 and staged.json()["state"] == "succeeded"
    result.staged = staged.json()
    return result


def admit(trial):
    result = check(trial)
    assert result.status_code == 202
    trial.response = result
    return result.json()["operation_id"]


def discovery_command(gateway, trial):
    return {
        "tenant_id": trial.protocol.tenant,
        "application_project_id": trial.project,
        "expected_designation_revision": gateway.designation,
        "boot_epoch": gateway.epoch,
        "boot_id": gateway.boot,
        "after_operation_id": None,
    }


def test_worker_observably_running_before_admission_picks_up_and_completes(
    protocol, tmp_path, caplog
):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key, admit=False) as trial:
                before = trial.client.get(trial.path).json()
                assert states(trial) == {} and journal(trial) == []
                async with running_worker(trial) as (worker, _stop):
                    await eventually(
                        lambda: "discover" in trial.control_observations, worker=worker
                    )
                    assert states(trial) == {} and not calls
                    operation = admit(trial)
                    await eventually(
                        lambda: states(trial).get(operation) == (trial.project, "succeeded", True),
                        worker=worker,
                    )
                    result = trial.client.get(trial.response.headers["location"]).json()
                    assert result["catalog_observation"]["model_ids"] == ["provider/model"]
                    assert result["catalog_observation"]["credential_promotion"] == "not_performed"
                assert calls == [("GET", "/v1/models", True)]
                assert journal(trial) == [("succeeded", True, True, result["catalog_observation"])]
                assert trial.client.get(trial.path).json() == before
                assert key not in json.dumps(result) and key not in caplog.text

    asyncio.run(run())


def test_lost_dispatch_reply_is_not_rediscovered_by_continuing_worker(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key, lose_dispatch_reply=True) as trial:
                async with running_worker(trial) as (worker, _stop):
                    await eventually(
                        lambda: journal(trial) == [("dispatched", False, True, None)],
                        worker=worker,
                    )
                    discoveries = trial.control_observations.count("discover")
                    await eventually(
                        lambda: trial.control_observations.count("discover") >= discoveries + 2,
                        worker=worker,
                    )
                    assert trial.control_observations.count("claim") == 1
                    assert trial.control_observations.count("dispatch") == 1
                assert journal(trial) == [("dispatched", False, True, None)]
                assert not calls and check(trial).status_code == 409

    asyncio.run(run())


def test_discovery_rejects_unknown_leaf_wrong_boot_and_replaced_boot(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog())) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                scope = {"tenant_id": protocol.tenant, "application_project_id": trial.project}
                expected = [trial.response.json()["operation_id"]]
                async with catalog_gateway(**trial.gateway_inputs) as old:
                    assert await old.discover(**scope) == expected
                    wrong = {**discovery_command(old, trial), "boot_id": uuid.uuid4().hex}
                    with pytest.raises(GatewayError):
                        await old._call("discover", wrong)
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
                            "discover",
                            canonical_json(discovery_command(old, trial)),
                            registry=old.registry,
                        )
                    async with catalog_gateway(
                        **{**trial.gateway_inputs, "expected_boot_epoch": 1}
                    ) as current:
                        with pytest.raises(GatewayError):
                            await old.discover(**scope)
                        assert await current.discover(**scope) == expected
                assert not calls and journal(trial) == []

    asyncio.run(run())


def test_discovery_filters_projects_environments_and_all_approved_profiles(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog())) as (policy, calls, _):
            with native_trial(
                protocol,
                tmp_path,
                policy,
                key,
                max_pending_checks=8,
                additional_projects=1,
                policy_variants=(("other-environment", "provider"), ("environment", "second")),
            ) as trial:
                original = trial.response.json()["operation_id"]
                second = admit(staged_candidate(trial, key, provider="second"))
                foreign_environment = admit(
                    staged_candidate(trial, key, environment="other-environment")
                )
                foreign_project = admit(staged_candidate(trial, key, project=trial.projects[1]))
                async with catalog_gateway(**trial.gateway_inputs) as gateway:
                    assert await gateway.discover(
                        tenant_id=protocol.tenant, application_project_id=trial.project
                    ) == sorted([original, second])
                    assert await gateway.discover(
                        tenant_id=protocol.tenant, application_project_id=trial.projects[1]
                    ) == [foreign_project]
                    for scope in (
                        {"tenant_id": protocol.tenant, "application_project_id": uuid.uuid4().hex},
                        {"tenant_id": uuid.uuid4().hex, "application_project_id": trial.project},
                    ):
                        with pytest.raises(GatewayError):
                            await gateway.discover(**scope)
                assert states(trial)[foreign_environment] == (trial.project, "accepted", False)
                assert not calls and journal(trial) == []

    asyncio.run(run())


def test_discovery_matches_exact_independently_approved_policy_digest(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog())) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key, control_max_models=99) as trial:
                async with catalog_gateway(**trial.gateway_inputs) as gateway:
                    assert (
                        await gateway.discover(
                            tenant_id=protocol.tenant, application_project_id=trial.project
                        )
                        == []
                    )
                assert states(trial)[trial.response.json()["operation_id"]] == (
                    trial.project,
                    "accepted",
                    False,
                )
                assert not calls and journal(trial) == []

    asyncio.run(run())


def test_denied_first_page_does_not_starve_next_page_or_other_project(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(
                protocol,
                tmp_path,
                policy,
                key,
                admit=False,
                max_pending_checks=10,
                additional_projects=1,
            ) as trial:
                candidates = [trial] + [staged_candidate(trial, key) for _ in range(8)]
                admitted = {admit(candidate): candidate for candidate in candidates}
                ordered = sorted(admitted)
                # Product revisions invalidate the first page's original pins;
                # no fixture changes claim state or writes operation selectors.
                for operation in ordered[:8]:
                    candidate = admitted[operation]
                    settings = {**candidate.record["settings"], "name": "Revised after admission"}
                    revised = trial.client.post(
                        candidate.path + "/revisions",
                        json={
                            "expected_revision": candidate.record["revision"],
                            "settings": settings,
                        },
                        headers=protocol.headers(candidate.session),
                    )
                    assert revised.status_code == 200
                other = admit(staged_candidate(trial, key, project=trial.projects[1]))
                async with running_worker(trial) as (worker, _stop):
                    await eventually(
                        lambda: (
                            states(trial).get(ordered[-1]) == (trial.project, "succeeded", True)
                            and states(trial).get(other) == (trial.projects[1], "succeeded", True)
                        ),
                        worker=worker,
                    )
                observed = states(trial)
                assert all(
                    observed[key] == (trial.project, "accepted", False) for key in ordered[:8]
                )
                assert calls == [("GET", "/v1/models", True)] * 2
                assert len(journal(trial)) == 2
                assert protocol.database.observe(
                    "SELECT operation_id FROM aep.model_catalog_claims "
                    "WHERE tenant_id=%s ORDER BY claimed_at",
                    (protocol.tenant,),
                ) == [(other,), (ordered[-1],)]

    asyncio.run(run())


@pytest.mark.parametrize("boundary", ["custody", "provider"])
def test_stop_joins_current_operation_before_closing_owned_resources(protocol, tmp_path, boundary):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(
            tmp_path, key, response(catalog("provider/model")), pause=boundary == "provider"
        ) as (policy, calls, provider_received):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                custody_received, release = threading.Event(), threading.Event()
                original = trial.custody._model_response

                def held_custody(request):
                    if request.command == "GET":
                        custody_received.set()
                        assert release.wait(5), "Fixture custody release did not arrive"
                    return original(request)

                if boundary == "custody":
                    trial.custody._model_response = held_custody
                async with running_worker(trial) as (worker, stop):
                    try:
                        await eventually(
                            custody_received.is_set
                            if boundary == "custody"
                            else provider_received.is_set,
                            worker=worker,
                        )
                        stop.set()
                        await asyncio.sleep(0.05)
                        assert not worker.done(), "Shutdown detached the active operation"
                    finally:
                        release.set()
                result = trial.client.get(trial.response.headers["location"]).json()
                expected = "succeeded" if boundary == "custody" else "reconciliation_required"
                assert result["state"] == expected
                assert calls == [("GET", "/v1/models", True)]
                assert len(journal(trial)) == 1

    asyncio.run(run())
