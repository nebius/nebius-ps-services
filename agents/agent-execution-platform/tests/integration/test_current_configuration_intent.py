"""Complete native-only intent through actual signed import and original custody.

Run --assert=plain. Declared roles, identity grants and infrastructure peers are
fixture setup. Product installation, login, drafts, import and compilation remain
the declared product transitions. No role qualification or persistence is claimed.
"""

import asyncio
import copy
from pathlib import Path

import pytest
from starlette.exceptions import HTTPException
from tests.fixtures.configuration_import import ImportPeer
from tests.fixtures.current_configuration_intent import declared_role_context, intent
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend import test_native_review_compilation as historical
from tests.integration.test_configuration_database import admin, opened, provision
from tests.integration.test_configuration_database import connections as connections
from tests.integration.test_configuration_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import trial as base_trial  # noqa: F401
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_configuration_import import desired_state
from tests.integration.test_current_native_review import (
    draft_history,
    import_desired,
    observe_cancellation,
    review_protocol,
    unchanged,
    wait_blocked,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_database import ConfigurationDatabaseError
from ai_support.deployment_control.configuration_inputs import PublicationError, digest

pytestmark = pytest.mark.local_network


@pytest.fixture
def trial(monkeypatch, request):
    declared_role_context(monkeypatch)
    return request.getfixturevalue("base_trial")


def arguments_for(protocol, environment, original):
    arguments, bindings, configurations = draft_history(protocol, environment)
    del arguments["raw_capability_selection"]
    arguments["raw_configuration_change"] = intent(
        original, project_id=protocol.project, bindings=bindings
    )
    return arguments, bindings, configurations


def test_complete_intent_digests_exact_history_and_immutable_context(
    trial, connections, monkeypatch
):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    environment = original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, bindings, configurations = arguments_for(protocol, environment, peer.original)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                imported = await import_desired(trial, peer, owner, values)
                before = unchanged(trial, root, protocol)
                for selected in (bindings, []):
                    raw = intent(peer.original, project_id=protocol.project, bindings=selected)
                    result = await owner.compile_current_configuration_change(
                        **{**arguments, "raw_configuration_change": raw}
                    )
                    assert result.intent_bytes == raw
                    assert result.candidate_digest == digest(raw)
                    assert result.configuration_digest == digest(
                        result.base.candidate.payload_bytes
                    )
                    assert result.base.import_receipt_sha256 == imported.digest
                    assert result.base.base_configuration_digest == digest(original.raw_payload)
                    assert (
                        result.base.base_commit_sha
                        == strict_json(original.raw_revision)["commit_sha"]
                    )
                    assert result.base.desired_generation == result.base.head_revision == 1
                    assert result.base.scope == (protocol.tenant, protocol.project, environment)
                    assert (
                        result.qualified_for_runtime is result.base.qualified_for_runtime is False
                    )
                    payload = strict_json(result.base.candidate.payload_bytes)
                    if not selected:
                        assert "native_resource_reviews" not in payload["spec"]
                    rows = payload["spec"].pop("native_resource_reviews", [])
                    assert len(rows) == len(selected)
                    for row in rows:
                        assert (
                            row["configuration"] == configurations[row["binding"]["resource_kind"]]
                        )
                        assert row["binding"] in selected
                    expected = strict_json(original.raw_payload)
                    assert not expected["spec"].pop("native_resource_reviews", [])
                    assert payload == expected
                    # Exact full role/policy declarations survive authenticated
                    # import; no role-qualification inference follows.
                    registry = strict_json(peer.original.raw_registry)
                    assert strict_json(raw)["selection"]["role_bindings"] == registry["roles"]
                    assert registry["policies"][0]["allowed_role_ids"] == [
                        registry["roles"][0]["role_id"]
                    ]
                    assert unchanged(trial, root, protocol) == before

        asyncio.run(run())


def test_each_pin_and_non_native_family_refuse_without_effects(trial, connections, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = arguments_for(protocol, environment, peer.original)
        body = strict_json(arguments["raw_configuration_change"])

        async def refuse(raw, exception=ConfigurationDatabaseError):
            before = unchanged(trial, root, protocol)
            with pytest.raises(exception):
                async with opened(trial, root, connections) as (owner, _):
                    await owner.compile_current_configuration_change(
                        **{**arguments, "raw_configuration_change": raw}
                    )
            assert unchanged(trial, root, protocol) == before

        async def run():
            await refuse(canonical_json(body), PublicationError)
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
            for field, value in (
                ("application_project_id", "foreign"),
                ("environment_id", "foreign"),
                ("repository_binding_id", "foreign"),
                ("base_commit_sha", "f" * 40),
                ("release_manifest_digest", "f" * 64),
            ):
                assert body[field] != value
                await refuse(canonical_json({**body, field: value}))
            changed = copy.deepcopy(body)
            changed["selection"]["role_bindings"][0]["max_tool_calls"] += 1
            await refuse(canonical_json(changed))
            changed = copy.deepcopy(body)
            assert changed["selection"]["service_bindings"]
            changed["selection"]["service_bindings"][0]["residency"] += "-changed"
            await refuse(canonical_json(changed))
            changed = copy.deepcopy(body)
            fixture_path = (
                Path(__file__).resolve().parents[2] / "docs/contracts/fixtures/domain.json"
            )
            fixtures = strict_json(fixture_path.read_bytes(), max_bytes=2 * 1024 * 1024)["fixtures"]
            # A declared hostile request, never a positive admitted integration.
            changed["selection"]["integration_profiles"].append(
                next(row["value"] for row in fixtures if row["name"] == "IntegrationProfile-valid")
            )
            await refuse(canonical_json(changed))

        asyncio.run(run())


def test_current_grants_and_expected_generation_remain_required(trial, connections, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = arguments_for(protocol, environment, peer.original)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
            before = unchanged(trial, root, protocol)
            with pytest.raises(PublicationError):
                async with opened(trial, root, connections) as (owner, _):
                    await owner.compile_current_configuration_change(
                        **{**arguments, "expected_desired_generation": 2}
                    )
            assert unchanged(trial, root, protocol) == before
            for role in ("integration-administrator", "credential-administrator"):
                credentials.revoke(protocol, role)
                try:
                    before = unchanged(trial, root, protocol)
                    with pytest.raises(HTTPException) as error:
                        async with opened(trial, root, connections) as (owner, _):
                            await owner.compile_current_configuration_change(**arguments)
                    assert error.value.status_code == 403
                    assert unchanged(trial, root, protocol) == before
                finally:
                    credentials.grant(protocol, role)

        asyncio.run(run())


@pytest.mark.parametrize("fault", ["revoke", "cancel"])
def test_head_wait_rechecks_authority_and_retains_cancellation_custody(
    trial, connections, monkeypatch, fault
):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    environment = original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = arguments_for(protocol, environment, peer.original)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
                before = historical.snapshot(protocol), desired_state(trial)
                with admin(trial) as blocker:
                    blocker.execute(
                        "SELECT revision FROM aep.configuration_publication_heads "
                        "WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
                        (original.expected_deployment_id, environment),
                    )
                    task = asyncio.create_task(
                        owner.compile_current_configuration_change(**arguments)
                    )
                    try:
                        await wait_blocked(
                            trial,
                            task,
                            owner._opened_connection.info.backend_pid,
                            blocker,
                            "%configuration_publication_heads%",
                        )
                        if fault == "revoke":
                            credentials.revoke(protocol, "credential-administrator")
                            blocker.rollback()
                            with pytest.raises(HTTPException) as error:
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert error.value.status_code == 403
                        else:
                            worker = await observe_cancellation(
                                owner, values, task, task_cancel=True
                            )
                            with pytest.raises(asyncio.CancelledError):
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert worker.done() and not owner._workers
                        assert (historical.snapshot(protocol), desired_state(trial)) == before
                    finally:
                        await asyncio.gather(task, return_exceptions=True)

        asyncio.run(run())
