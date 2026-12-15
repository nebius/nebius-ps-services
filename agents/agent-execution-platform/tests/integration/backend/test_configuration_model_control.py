"""Native controller composition with explicit synthetic original/TLS prerequisites.

Real current M71 SQL, Domain, original connection and fixed Thread/task dispatch.
No allocation producer, provider send, installed startup or genuine TLS claim.
"""

import asyncio
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.integration.backend import test_controller_authority as authority_fixture
from tests.integration.backend.test_controller_authority import (
    enroll_fixture,
    joined,
    original_fixture,
)

from ai_support.contracts import strict_json
from ai_support.deployment_control import configuration_model_control as control
from ai_support.deployment_control import controller_authority as authority
from ai_support.deployment_control.transport import _SCOPE_KEY

pytestmark = pytest.mark.local_network


@pytest.fixture
def database():
    yield from authority_fixture.database.__wrapped__()


def controller(owner, arguments):
    # Synthetic setup is deliberately outside the production constructor.
    selected = object.__new__(control.ModelQualificationControl)
    selected._owner, selected._domain = owner, arguments["domain"]
    payload = strict_json(owner._lineage.payload_raw)
    selected._binding = payload["binding"]
    identity = payload["origin"]["identity"]
    selected._deployment, selected._environment = (
        identity["deployment_id"],
        identity["environment_id"],
    )
    selected._profile = control.ModelProbeProfile(
        "fixture-template",
        "a" * 64,
        Path("/fixture/ca"),
        Path("/fixture/cert"),
        Path("/fixture/key"),
    )
    selected._coordination = SimpleNamespace()
    return selected


def test_actual_controller_missing_import_refuses_on_original_connection_and_fresh_phases(
    database, monkeypatch
):
    entered = []
    original = authority._phase

    @contextmanager
    def observe(invocation):
        with original(invocation) as phase:
            entered.append((phase, phase.connection, phase._lease.identity))
            yield phase

    with original_fixture(monkeypatch, database) as (owner, arguments):
        # Explicit fixture setup before the declared controller workflow.
        # Synthetic enrollment authority is not a product issuer/readiness claim.
        joined(owner, arguments, lambda phase: enroll_fixture(owner, phase._lease, monkeypatch))
        monkeypatch.setattr(authority, "_phase", observe)
        selected = controller(owner, arguments)

        def forbidden(*_args, **_kwargs):
            pytest.fail("replacement connection or external refresh")

        monkeypatch.setattr(control.psycopg, "connect", forbidden)
        result = asyncio.run(
            selected.execute(
                {_SCOPE_KEY: arguments["peer"]}, arguments["selector_bytes"], owner._cancel
            )
        )
        value = strict_json(result)
        assert value["state"] == "failed"
        assert value["blocking_codes"] == ["qualification_unavailable"]
        assert len(entered) == 3  # inspect, prepare/import refusal, preclaim refusal
        assert all(row[1] is owner._opened_connection for row in entered)
        assert len({row[0]._lease.identity[3] for row in entered}) == 3
        for phase, _, _ in entered:
            with pytest.raises(ValueError, match="phase_stale"):
                phase.check()


def test_controller_rejects_substituted_cancel_event_before_dispatch(database, monkeypatch):
    from threading import Event

    with original_fixture(monkeypatch, database) as (owner, arguments):
        selected = controller(owner, arguments)
        with pytest.raises(ValueError, match="cancellation_owner_changed"):
            asyncio.run(
                selected.execute(
                    {_SCOPE_KEY: arguments["peer"]}, arguments["selector_bytes"], Event()
                )
            )
        assert not owner._workers


def test_accounting_reopens_actual_phase_and_rejects_provider_thread(database, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from ai_support.contracts import canonical_json
    from ai_support.deployment_control import configuration_verification as verification
    from ai_support.deployment_control.configuration_inputs import CanonicalRecord

    with original_fixture(monkeypatch, database) as (owner, arguments):
        selected = controller(owner, arguments)
        phases = []
        original = authority._phase

        @contextmanager
        def observe(invocation):
            with original(invocation) as phase:
                phases.append(phase)
                yield phase

        monkeypatch.setattr(authority, "_phase", observe)

        async def fixed(invocation):
            with authority._phase(invocation) as phase:
                operation = phase.operation
            attempt = verification.VerificationAttemptOwner(
                verification._ATTEMPT_TOKEN,
                connection=invocation.connection,
                binding=selected._binding,
                invocation=invocation,
                raw_plan=b"{}",
                plan=SimpleNamespace(fixture_manifest_bytes=b"{}"),
                trial=SimpleNamespace(manifest_bytes=b"{}"),
                deployment_id=selected._deployment,
                environment_id=selected._environment,
                original_operation=operation,
            )
            attempt._attempt_bytes = canonical_json(
                {
                    "attempt_id": "attempt",
                    "verification_id": "verification",
                    "reservation_id": "reservation",
                    "operation_id": operation["record"]["operation_id"],
                }
            )
            ids = dict(
                deployment_id=selected._deployment,
                environment_id=selected._environment,
                verification_id="verification",
                reservation_id="reservation",
                operation_id=operation["record"]["operation_id"],
            )
            # Only accounting record facts are replaced. Real current phase and
            # all database admission/locks run for the actual consumer.
            monkeypatch.setattr(
                verification,
                "_read_verification_grant",
                lambda *_a, **_k: (
                    CanonicalRecord(canonical_json({"grant": {"original": True}})),
                    {
                        "attempt_id": "attempt",
                        "state": "claimed",
                        "revision": 3,
                        "settled_cost_microunits": None,
                    },
                ),
            )
            monkeypatch.setattr(
                verification, "_reference", lambda *_: SimpleNamespace(record={"original": True})
            )
            try:
                report = attempt.read_accounting(**ids)
                assert report["state"] == "claimed" and report["reservation_revision"] == 3
                assert len(phases) == 2 and phases[0] is not phases[1]
                with (
                    ThreadPoolExecutor(max_workers=1) as pool,
                    pytest.raises(ValueError, match="joined_execution_required"),
                ):
                    pool.submit(attempt.read_accounting, **ids).result(timeout=2)
                return b"complete"
            finally:
                verification._ATTEMPTS.discard(attempt)

        selected._execute_fixed = fixed
        assert (
            asyncio.run(
                selected.execute(
                    {_SCOPE_KEY: arguments["peer"]}, arguments["selector_bytes"], owner._cancel
                )
            )
            == b"complete"
        )


def test_empty_enrollment_head_refuses_and_preserves_original_operation(database, monkeypatch):
    before = database[0].observe("SELECT state,record FROM aep.project_model_operations")
    with original_fixture(monkeypatch, database) as (owner, arguments):
        selected = controller(owner, arguments)
        with pytest.raises(ValueError, match="configuration_model_control_unavailable"):
            asyncio.run(
                selected.execute(
                    {_SCOPE_KEY: arguments["peer"]}, arguments["selector_bytes"], owner._cancel
                )
            )
    assert database[0].observe("SELECT state,record FROM aep.project_model_operations") == before
    assert database[0].observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]


def test_claimed_operation_is_read_back_without_presend_refusal_or_new_send(database, monkeypatch):
    from ai_support.model_configurations.qualification_store import _claim_probe_operation

    with original_fixture(monkeypatch, database) as (owner, arguments):
        # Declared synthetic setup: enrollment and an original phase-owned claim.
        # This does not establish an allocation producer or provider execution.
        joined(owner, arguments, lambda phase: enroll_fixture(owner, phase._lease, monkeypatch))
        joined(
            owner,
            arguments,
            lambda phase: _claim_probe_operation(
                phase.connection, phase=phase, operation=phase.operation
            ),
        )
        before = database[0].observe(
            "SELECT state,send_claimed_at FROM aep.project_model_operations"
        )
        selected = controller(owner, arguments)
        result = asyncio.run(
            selected.execute(
                {_SCOPE_KEY: arguments["peer"]}, arguments["selector_bytes"], owner._cancel
            )
        )
        assert strict_json(result)["state"] == "running"
        assert (
            database[0].observe("SELECT state,send_claimed_at FROM aep.project_model_operations")
            == before
        )
        assert database[0].observe(
            "SELECT count(*) FROM aep.configuration_verification_grants"
        ) == [(0,)]
