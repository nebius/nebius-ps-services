"""Scripted loop/protocol controls; actual gateway delivery has separate native tests."""

import asyncio
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.deployment_control.inputs import Leaf
from ai_support.model_connections.catalog_policy import CatalogApprovals
from ai_support.model_connections.credential_custody import CustodyUncertain
from ai_support.model_gateway import catalog_control, registry
from ai_support.model_gateway.catalog_contracts import catalog_command
from ai_support.model_gateway.catalog_executor import CatalogExecutor
from ai_support.model_gateway.catalog_startup import run_catalog_gateway
from ai_support.model_gateway.catalog_transport import CatalogObservation
from ai_support.model_gateway.contracts import GatewayError


def executor():
    # Only exercise the loop and response parser here, without inventing a boot,
    # custody receipt or runtime qualification. Native tests construct real owners.
    value = object.__new__(CatalogExecutor)
    value.designation, value.epoch, value.boot = 1, 1, "boot"
    value.environment, value._running = "dev", False
    value.approvals = SimpleNamespace(approved_scopes=lambda _env: (("tenant", "a"),))
    return value


def command():
    return {
        "tenant_id": "tenant",
        "application_project_id": "a",
        "expected_designation_revision": 1,
        "boot_epoch": 1,
        "boot_id": "boot",
        "after_operation_id": None,
    }


def page(items, after=None):
    return {
        "tenant_id": "tenant",
        "application_project_id": "a",
        "after_operation_id": after,
        "operation_ids": items,
    }


@pytest.mark.parametrize("action", ["discover", "claim", "dispatch", "complete", "status"])
@pytest.mark.parametrize("change", ["none", "reassigned", "reboot", "return"])
def test_catalog_keeps_the_original_gateway_until_return(monkeypatch, action, change):
    trial = _catalog_trial(monkeypatch, action, change)
    if change == "none":
        response = trial.run()
        if action == "dispatch":
            assert response == {"claim_id": "claim", "send_permitted": True}
            assert trial.committed == ["dispatched"]
        elif action == "claim":
            assert response["gateway"]["registration_id"] == "registration"
            assert trial.committed == ["held"]
        elif action == "complete":
            assert trial.committed == ["failed"]
        else:
            assert response == (page(["op"]) if action == "discover" else {"state": "running"})
            assert not trial.committed
    else:
        with pytest.raises(GatewayError, match="Model catalog command refused"):
            trial.run()
        assert not trial.committed
        if change == "reassigned":
            assert not trial.locked
        if change == "reboot":
            assert trial.locked and not trial.attempted


@pytest.mark.parametrize("action", ["claim", "dispatch"])
@pytest.mark.parametrize("deadline", ["actor", "operation", "staged"])
@pytest.mark.parametrize("boundary", ["claim_lock", "return"])
def test_catalog_deadlines_after_wait_and_before_commit(monkeypatch, action, deadline, boundary):
    trial = _catalog_trial(monkeypatch, action, boundary, deadline)
    with pytest.raises(GatewayError, match="Model catalog command refused"):
        trial.run()
    assert trial.locked and not trial.committed
    assert trial.attempted == ([] if boundary == "claim_lock" else [action])


def test_catalog_replay_returns_held_claim_but_never_reissues_send(monkeypatch):
    held = _catalog_trial(monkeypatch, "claim", "held")
    assert held.run()["claim_id"] == "claim"
    assert not held.attempted and not held.committed
    replay = _catalog_trial(monkeypatch, "dispatch", "dispatched")
    assert replay.run() == {"claim_id": "claim", "send_permitted": False}
    assert not replay.attempted and not replay.committed


def test_catalog_late_completion_still_records(monkeypatch):
    completion = _catalog_trial(monkeypatch, "complete", "claim_lock", "operation")
    completion.run()
    assert completion.committed == ["failed"]


@pytest.mark.parametrize("action", ["discover", "claim", "dispatch", "complete", "status"])
@pytest.mark.parametrize("change", ["initial", "old_boot", "old_epoch", "old_designation"])
def test_catalog_invalid_initial_read_never_opens_tenant_transaction(monkeypatch, action, change):
    trial = _catalog_trial(monkeypatch, action, change)
    with pytest.raises(GatewayError, match="Model catalog command refused"):
        trial.run()
    assert trial.transaction == 1 and not trial.locked


def _catalog_trial(monkeypatch, action, change, deadline="actor"):
    """Script database boundaries only. No custody, provider or qualification."""
    start = datetime(2026, 1, 1, tzinfo=UTC)
    cutoff = start + timedelta(seconds=5)
    later = start + timedelta(minutes=1)
    revision = 2 if change == "reassigned" else 1
    peer = Leaf("a" * 64, start, later)
    expires = cutoff if deadline == "actor" else later
    staged = {
        "eligible_until": cutoff if deadline == "staged" else later,
        "operation_id": "stage",
        "generation": 1,
        "secret_location": {},
        "context": {"nonce": "test", "custody": {}},
    }
    new_claim = action == "claim" and change != "held"
    operation = {
        "expires_at": cutoff if deadline == "operation" else later,
        "state": "accepted" if new_claim else "held",
        "finished": False,
        "record": {"state": "running"},
    }
    approval = SimpleNamespace(record={"max_models": 1}, digest="b" * 64)
    control = SimpleNamespace(
        deployment="deployment",
        environment="dev",
        binding={},
        _url="unused",
        _domain=SimpleNamespace(registry=ContractRegistry() if action == "complete" else None),
        _catalog_approvals=CatalogApprovals(b"[]", b""),
    )
    trial = SimpleNamespace(
        committed=[], attempted=[], locked=False, transaction=0, now=start, returning=False
    )
    transitions = []

    @contextmanager
    def transaction():
        trial.transaction += 1
        yield
        trial.committed.extend(transitions)

    def transition(*args, observation=None):
        assert (observation is not None) == (action == "complete")
        transitions.append(args[-1])
        return operation["record"]

    def execute(query, _values=None):
        if "FROM aep.model_gateway_designations" in query:
            row = (1 if trial.transaction == 1 else revision, "registration")
        elif "FROM aep.lifecycle_registrations" in query:
            if change == "initial" or (trial.returning and change == "return"):
                trial.now = cutoff
            row = ("registration", "instance", 1, peer.fingerprint, start, later, expires)
        elif "FROM aep.model_gateway_boots" in query:
            trial.locked = trial.transaction == 2
            if trial.locked and change == "reboot":
                row = ("registration", revision, 2, "replacement")
            else:
                row = ("registration", revision if trial.locked else 1, 1, "boot")
        elif "FROM aep.tenants" in query:
            row = ("tenant",)
        elif "FROM aep.model_catalog_claims" in query:
            if change == "claim_lock":
                trial.now = cutoff
            claim = {"claim_id": "claim", "gateway": gateway, "policy": approval.record}
            dispatched = start if change == "dispatched" else None
            row = None if new_claim else (claim, dispatched, None)
            trial.returning = action == "status"
        elif query.startswith(
            ("INSERT INTO aep.model_catalog_claims", "UPDATE aep.model_catalog_claims")
        ):
            trial.attempted.append(action)
            trial.returning = True
            row = None
        else:
            raise AssertionError(query)
        return SimpleNamespace(fetchone=lambda: row)

    def discover(*_):
        trial.returning = True
        return page(["op"])

    gateway = {
        "registration_id": "registration",
        "registration_revision": 1,
        "designation_revision": revision,
        "boot_epoch": 1,
        "boot_id": "boot",
    }
    db = SimpleNamespace(transaction=transaction, execute=execute)
    monkeypatch.setattr(catalog_control.psycopg, "connect", lambda *_a, **_kw: nullcontext(db))
    monkeypatch.setattr(catalog_control, "peer_from_scope", lambda _: peer)
    for name in ("_bounds", "_owner", "_scope", "_guard"):
        monkeypatch.setattr(catalog_control, name, lambda *_: None)
    monkeypatch.setattr(catalog_control, "_current", lambda *_: (staged, approval))
    monkeypatch.setattr(catalog_control, "_operation", lambda *_a, **_kw: operation)
    monkeypatch.setattr(catalog_control, "_transition", transition)
    monkeypatch.setattr(catalog_control, "_discover", discover)
    monkeypatch.setattr(registry, "_clock", lambda _: trial.now)
    value = command()
    if change == "old_designation":
        value["expected_designation_revision"] = 2
    elif change == "old_epoch":
        value["boot_epoch"] = 2
    elif change == "old_boot":
        value["boot_id"] = "other"
    if action != "discover":
        del value["after_operation_id"]
        value["catalog_operation_id"] = "op"
        if action != "claim":
            value["claim_id"] = "claim"
        if action == "complete":
            value["observation"] = CatalogObservation("not_sent", 0, None).record()
    trial.run = lambda: catalog_control.handle_catalog(control, action, {}, canonical_json(value))
    return trial


def test_discovery_command_is_closed_and_cannot_carry_claim_or_authority():
    original = command()
    assert catalog_command("discover", canonical_json(original)) == original
    for field, value in (
        ("claim_id", "claim"),
        ("catalog_operation_id", "op"),
        ("limit", 10000),
        ("permission", True),
        ("endpoint", "https://example.invalid"),
        ("after_operation_id", []),
        ("boot_epoch", True),
    ):
        with pytest.raises(GatewayError):
            catalog_command("discover", canonical_json({**original, field: value}))
    for field in original:
        with pytest.raises(GatewayError):
            catalog_command(
                "discover", canonical_json({k: v for k, v in original.items() if k != field})
            )


def test_approved_scopes_and_digests_do_not_merge_environments_or_profiles():
    rows = [
        {
            "selector": dict(
                zip(
                    (
                        "tenant_id",
                        "application_project_id",
                        "environment_id",
                        "provider_profile_id",
                    ),
                    values,
                    strict=True,
                )
            )
        }
        for values in (
            ("tenant", "a", "dev", "one"),
            ("tenant", "a", "dev", "two"),
            ("tenant", "b", "dev", "one"),
            ("tenant", "a", "prod", "one"),
            ("foreign", "a", "dev", "one"),
        )
    ]
    approvals = CatalogApprovals(canonical_json(rows), b"fixture")
    assert approvals.approved_scopes("dev") == (("foreign", "a"), ("tenant", "a"), ("tenant", "b"))
    assert approvals.approved_scopes("missing") == ()
    dev = approvals.scope_digests("tenant", "a", "dev")
    assert len(dev) == 2 and len(set(dev)) == 2
    assert not set(dev) & set(approvals.scope_digests("tenant", "a", "prod"))
    assert not set(dev) & set(approvals.scope_digests("foreign", "a", "dev"))
    assert approvals.scope_digests("tenant", "missing", "dev") == ()


@pytest.mark.parametrize(
    "reply",
    [
        page(["z", "y"], "a"),
        page(["z", "z"], "a"),
        page(["a"], "a"),
        page([""], "a"),
        page([None], "a"),
        page([f"z{i}" for i in range(9)], "a"),
        {**page(["z"], "a"), "tenant_id": "foreign"},
        {**page(["z"], "a"), "application_project_id": "foreign"},
        page(["z"], None),
        {**page(["z"], "a"), "send_permitted": True},
        page("z", "a"),
        [],
    ],
)
def test_discovery_rejects_foreign_unbounded_or_incoherent_pages(reply):
    async def run():
        owner = executor()
        owner._call = AsyncMock(return_value=reply)
        with pytest.raises(ValueError):
            await owner.discover(
                tenant_id="tenant", application_project_id="a", after_operation_id="a"
            )
        assert owner._call.await_count == 1

    asyncio.run(run())


def test_scopes_rotate_and_cursors_advance_past_refusals_then_see_lower_insert():
    async def run():
        owner, stop = executor(), asyncio.Event()
        owner.approvals = SimpleNamespace(
            approved_scopes=lambda _env: (("tenant", "a"), ("tenant", "b"))
        )
        visits, sends = [], []
        first = True

        async def discover(*, tenant_id, application_project_id, after_operation_id=None):
            nonlocal first
            visits.append((application_project_id, after_operation_id))
            if application_project_id == "b":
                return ["b0"] if after_operation_id is None else []
            if after_operation_id is None:
                if first:
                    first = False
                    return [f"a{i}" for i in range(8)]
                return ["a-early"]
            return ["a8"] if after_operation_id == "a7" else []

        async def execute(*, tenant_id, application_project_id, operation_id):
            sends.append(operation_id)
            if operation_id == "a0":
                raise GatewayError("refused")
            if operation_id == "a1":
                raise CustodyUncertain("unknown")
            if operation_id == "a-early":
                stop.set()

        owner.discover, owner.execute = discover, execute
        await asyncio.wait_for(owner.run(stop_event=stop, poll_interval_seconds=0.05), 2)
        assert visits[:6] == [
            ("a", None),
            ("b", None),
            ("a", "a7"),
            ("b", "b0"),
            ("a", "a8"),
            ("b", None),
        ]
        assert visits[6] == ("a", None)
        assert sends.count("a0") == sends.count("a1") == 1
        assert sends[-1] == "a-early" and "a8" in sends
        assert not owner._running

    asyncio.run(run())


def test_stop_joins_inflight_operation_and_does_not_start_next():
    async def run():
        owner, stop, entered, release = (
            executor(),
            asyncio.Event(),
            asyncio.Event(),
            asyncio.Event(),
        )
        owner.discover = AsyncMock(return_value=["first", "second"])
        executed = []

        async def execute(**kwargs):
            executed.append(kwargs["operation_id"])
            entered.set()
            await release.wait()

        owner.execute = execute
        task = asyncio.create_task(owner.run(stop_event=stop, poll_interval_seconds=30))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            with pytest.raises(GatewayError):
                await owner.run(stop_event=stop)
            stop.set()
            await asyncio.sleep(0)
            assert not task.done()
        finally:
            release.set()
            await asyncio.wait_for(task, 1)
        assert executed == ["first"] and not owner._running

    asyncio.run(run())


def test_idle_stop_is_prompt_and_discovery_failure_is_not_retried():
    async def run():
        owner, stop, observed = executor(), asyncio.Event(), asyncio.Event()

        async def empty(**_kwargs):
            observed.set()
            return []

        owner.discover = AsyncMock(side_effect=empty)
        owner.execute = AsyncMock()
        task = asyncio.create_task(owner.run(stop_event=stop, poll_interval_seconds=30))
        await observed.wait()
        stop.set()
        await asyncio.wait_for(task, 1)
        assert owner.discover.await_count == 1 and owner.execute.await_count == 0
        stop.clear()
        owner.discover = AsyncMock(side_effect=GatewayError("control unavailable"))
        with pytest.raises(GatewayError):
            await owner.run(stop_event=stop)
        assert owner.discover.await_count == 1 and not owner._running

    asyncio.run(run())


@pytest.mark.parametrize("interval", [False, None, "1", 0, 0.049, 31, float("nan"), float("inf")])
def test_invalid_worker_inputs_never_boot(monkeypatch, interval):
    boot = Mock(side_effect=AssertionError("invalid configuration reached boot"))
    monkeypatch.setattr("ai_support.model_gateway.catalog_startup.catalog_gateway", boot)

    async def run():
        with pytest.raises(GatewayError):
            await run_catalog_gateway(stop_event=asyncio.Event(), poll_interval_seconds=interval)

    asyncio.run(run())
    boot.assert_not_called()


def test_stopped_worker_does_not_boot(monkeypatch):
    boot = Mock(side_effect=AssertionError("stopped worker reached boot"))
    monkeypatch.setattr("ai_support.model_gateway.catalog_startup.catalog_gateway", boot)

    async def run():
        stop = asyncio.Event()
        stop.set()
        await run_catalog_gateway(stop_event=stop)

    asyncio.run(run())
    boot.assert_not_called()
