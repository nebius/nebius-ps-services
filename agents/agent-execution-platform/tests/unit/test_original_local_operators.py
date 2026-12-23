"""Declared unit faults; original producer and SQL acceptance use native tests."""

import asyncio
import os
import threading
from time import monotonic
from types import SimpleNamespace

import pytest
from tests.unit.test_installation_database_io import Process
from tests.unit.test_installation_database_io import payload as payload

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.installation_local_operators import _OperatorOwner
from ai_support.local_operators import transaction_io as transport
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.common import ArgonPool
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.transactions import validate_action


@pytest.mark.parametrize(
    "fault", ["slow_admission", "slow_headers", "slow_body", "expiry", "cancel"]
)
def test_original_admission_and_secret_io_have_separate_bounded_lifetimes(
    tmp_path, monkeypatch, fault
):
    import base64
    import secrets
    import ssl

    import httpx

    from ai_support.deployment_control import installation_journal_custody as adapter
    from ai_support.local_operators.custody import _CUSTODY_IO_TIMEOUT, CustodyUnknown, LocalCustody

    token_file = tmp_path / "token"
    token_file.write_text(secrets.token_urlsafe(32))
    token_file.chmod(0o600)
    raw, events = secrets.token_bytes(32), []
    document = canonical_json(
        {
            "apiVersion": "v1",
            "kind": "Secret",
            "type": "Opaque",
            "immutable": True,
            "metadata": {"namespace": "control", "name": "seed-test", "uid": "uid-test"},
            "data": {"totp_seed": base64.b64encode(raw).decode()},
        }
    )

    async def scenario():
        entered = asyncio.Event()

        async def gate(request):
            events.append("admission")
            entered.set()
            if fault == "expiry":
                async with asyncio.timeout(0.01):
                    await asyncio.sleep(1)
            elif fault in {"slow_admission", "cancel"}:
                await asyncio.sleep(3.2)
            events.append("admitted")

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                if fault == "slow_body":
                    await asyncio.sleep(3.2)
                yield document

            async def aclose(self):
                events.append("body-closed")

        async def handler(request):
            assert _CUSTODY_IO_TIMEOUT not in request.extensions
            events.append("sent")
            if fault == "slow_headers":
                await asyncio.sleep(3.2)
            return httpx.Response(200, stream=Body())

        actual_client = httpx.AsyncClient
        monkeypatch.setattr(adapter, "_tls_bytes", lambda _ca: ssl.create_default_context())
        monkeypatch.setattr(
            adapter.httpx,
            "AsyncClient",
            lambda **kwargs: actual_client(transport=httpx.MockTransport(handler), **kwargs),
        )
        resolver = adapter._Resolver(
            SimpleNamespace(
                namespace="control", api_origin="https://fixture.invalid", token_file=token_file
            ),
            b"unit mock TLS input",
            gate,
        )

        async def observe():
            async with LocalCustody(resolver).observe("seed-test", "totp_seed") as material:
                assert material.reveal() == raw

        async with resolver._client:
            if fault == "slow_admission":
                await observe()
            elif fault == "cancel":
                task = asyncio.create_task(observe())
                await entered.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(CustodyUnknown):
                    await observe()
        assert resolver._client.is_closed

    asyncio.run(scenario())
    if fault in {"expiry", "cancel"}:
        assert events == ["admission"]
    else:
        assert events[:3] == ["admission", "admitted", "sent"]
        if fault != "slow_headers":
            assert events[-1] == "body-closed"


def test_manifest_group_budget_stops_loading_remaining_references():
    from ai_support.local_operators.original_inputs import _pairs

    loaded = []

    def read(path):
        loaded.append(path)
        return b"unit"

    with pytest.raises(LocalOperatorError):
        _pairs([["a", "first"], ["b", "overflow"], ["c", "unread"]], read, 3, byte_budget=4)
    assert loaded == ["first", "overflow"]


@pytest.mark.parametrize("expires", [10, 100])
def test_waiting_confirmation_refreshes_or_expires_without_reserving(
    tmp_path, monkeypatch, expires
):
    from ai_support.local_operators import __main__ as cli
    from ai_support.local_operators.inputs import require

    tmp_path.chmod(0o700)
    path = tmp_path / "factors"
    clock, refreshed = [0], []
    values = {"password": "unit-only", "totp": "123456", "confirmation_nonce": "b" * 64}
    actual_sleep = asyncio.sleep

    async def advance(_seconds):
        clock[0] += 21
        await actual_sleep(0)

    async def fresh():
        refreshed.append(clock[0])
        path.write_bytes(canonical_json(values))
        path.chmod(0o600)

    owner = SimpleNamespace(local=lambda: require(clock[0] < expires), fresh=fresh)
    monkeypatch.setattr(cli, "monotonic", lambda: clock[0])
    monkeypatch.setattr(cli.asyncio, "sleep", advance)
    if expires == 10:
        with pytest.raises(LocalOperatorError):
            asyncio.run(cli._confirmation_factors(SimpleNamespace(_owner=owner), path))
        assert not path.exists() and not refreshed
    else:
        assert asyncio.run(cli._confirmation_factors(SimpleNamespace(_owner=owner), path)) == values
        assert refreshed == [21]


@pytest.mark.parametrize("cancel", [False, True])
def test_confirmation_reads_only_new_input_after_readiness(tmp_path, capsys, cancel):
    from ai_support.local_operators.__main__ import _confirmation_factors

    tmp_path.chmod(0o700)
    path = tmp_path / "factors"
    checks = []
    owner = SimpleNamespace(local=lambda: checks.append("custody"))
    values = {"password": "unit-only", "totp": "123456", "confirmation_nonce": "a" * 64}

    async def execute():
        task = asyncio.create_task(_confirmation_factors(SimpleNamespace(_owner=owner), path))
        await asyncio.sleep(0)
        assert capsys.readouterr().err == "Ready for protected confirmation factors.\n"
        assert not path.exists() and not task.done() and checks
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            path.write_bytes(canonical_json(values))
            path.chmod(0o600)
            assert await task == values
            with pytest.raises(LocalOperatorError):
                await _confirmation_factors(SimpleNamespace(_owner=owner), path)
        assert not capsys.readouterr().out

    asyncio.run(execute())


@pytest.mark.parametrize("publication", [False, True])
def test_manifest_envelope_uses_its_megabyte_limit(tmp_path, monkeypatch, publication):
    from datetime import UTC, datetime, timedelta

    from ai_support.local_operators import original_inputs as loader

    tmp_path.chmod(0o700)
    manifest = {
        name: {}
        for name in (
            "original_inputs",
            "selection",
            "review_inputs",
            "verifier",
            "witness",
            "runtime",
        )
    }
    manifest.update(
        format="aep.original-local-journal-publication-inputs.v1"
        if publication
        else "aep.original-local-operators-inputs.v1",
        environment_root="/root",
        private_directory="/private",
        expires_at=(datetime.now(UTC) + timedelta(seconds=120)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    # Several valid-length references exceed the factor-file limit in aggregate.
    manifest["original_inputs"] = {
        "reference-" + str(index): "/" + "x" * 4000 for index in range(5)
    }
    raw = canonical_json(manifest)
    assert 16_384 < len(raw) < loader.MAX_BYTES
    path = tmp_path / "manifest"
    path.write_bytes(raw)
    path.chmod(0o600)

    class ReachedCarrier(Exception):
        pass

    def carrier(kind, value):
        assert value == manifest["original_inputs"]
        raise ReachedCarrier

    monkeypatch.setattr(loader, "_carrier", carrier)
    with pytest.raises(ReachedCarrier):
        selected = (
            loader.load_journal_publication_inputs if publication else loader.load_operator_inputs
        )
        selected(path)
    other = loader.load_operator_inputs if publication else loader.load_journal_publication_inputs
    with pytest.raises(LocalOperatorError):
        other(path)


@pytest.mark.parametrize("cutoff", [None, "cancel", "deadline"])
def test_sql_result_withheld_when_cutoff_arrives_during_reap(
    payload, tmp_path, monkeypatch, cutoff
):
    tmp_path.chmod(0o700)
    cancel = threading.Event()
    clock = [monotonic()]
    end = clock[0] + 10

    def launch(argv, **kwargs):
        request, credential, reply = kwargs["pass_fds"]
        assert strict_json(os.read(request, 100_000))["action"] == "platform_probe"
        assert os.read(credential, 4097) == b"unit-password"
        assert os.fstat(reply).st_mode & 0o077 == 0
        os.write(reply, canonical_json({"completed_enrollment": False}))
        return Process()

    monkeypatch.setattr(transport.subprocess, "Popen", launch)
    monkeypatch.setattr(transport.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        transport.OperatorChildOwner,
        "_receive",
        staticmethod(
            lambda *_: {
                "state": "completed",
                "implementation": "binary",
                "libpq_version": 180006,
            }
        ),
    )
    original_reap = transport.OperatorChildOwner._reap

    def reap(owner, attempt):
        quiet = original_reap(attempt)
        if cutoff == "cancel":
            cancel.set()
        elif cutoff == "deadline":
            clock[0] = end
        return quiet

    monkeypatch.setattr(transport.OperatorChildOwner, "_reap", reap)
    owner = transport.OperatorChildOwner(tmp_path)
    result = owner.run(payload, "platform_probe", {}, b"unit-password", b"unit-ca", end, cancel)
    expected = (
        transport.OperatorTransactionObservation("unresolved", True)
        if cutoff
        else transport.OperatorTransactionObservation(
            "completed", True, {"completed_enrollment": False}
        )
    )
    assert result == expected
    assert owner.close() and not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "action,data",
    [
        ("initialize", {}),
        ("platform_probe", {"url": "override"}),
        ("confirmation_complete", {}),
        ("factor_stage", {}),
    ],
)
def test_closed_actions_reject_initialize_overrides_and_partial_data(action, data):
    with pytest.raises(LocalOperatorError):
        validate_action(action, data)


def test_nonlast_argon_borrower_joins_cancelled_waiters_actual_work():
    first, second = ArgonPool(), ArgonPool()
    entered, release, closing = threading.Event(), threading.Event(), threading.Event()

    def blocked():
        entered.set()
        assert release.wait(5)

    def close_first():
        closing.set()
        first.close()

    async def execute():
        waiter = asyncio.create_task(first.run(blocked))
        await asyncio.to_thread(entered.wait, 5)
        assert entered.is_set()
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        cleanup = asyncio.create_task(asyncio.to_thread(close_first))
        try:
            await asyncio.to_thread(closing.wait, 5)
            assert closing.is_set()
            await asyncio.sleep(0.025)
            assert not cleanup.done() and first.pending
        finally:
            release.set()
            await cleanup
        assert not first.pending
        assert await second.run(lambda: 7) == 7

    try:
        asyncio.run(execute())
    finally:
        release.set()
        first.close()
        second.close()


def test_completed_cleanup_keeps_simultaneous_cancellation(monkeypatch):
    finished = []
    owner = _OperatorOwner.__new__(_OperatorOwner)
    owner.active, owner.stop = True, threading.Event()
    owner._sql_close = owner._argon_close = None
    owner.sql = SimpleNamespace(close=lambda: finished.append("sql") or True)
    owner.argon = SimpleNamespace(close=lambda: finished.append("argon"))

    async def http_close():
        finished.append("http")
        return True

    owner.http = SimpleNamespace(close=http_close)
    actual_wait = asyncio.wait_for
    interrupted = False

    async def completion_cancel(awaitable, timeout):
        nonlocal interrupted
        result = await actual_wait(awaitable, timeout)
        if not interrupted:
            interrupted = True
            asyncio.current_task().cancel()
            await asyncio.sleep(0)
        return result

    monkeypatch.setattr(asyncio, "wait_for", completion_cancel)

    async def execute():
        with pytest.raises(asyncio.CancelledError):
            await owner.close()
        assert finished == ["sql", "argon", "http"]
        assert owner._sql_close.done() and owner._argon_close.done()
        assert not owner.active and owner.stop.is_set()

    asyncio.run(execute())


@pytest.mark.parametrize(
    "arguments",
    [
        ["initialize"],
        ["prepare", "--binding-file", "unused", "--database-file", "unused"],
        [
            "status",
            "--installation-inputs-file",
            "unused",
            "--command-file",
            "unused",
            "--protected-key-file",
            "unused",
        ],
    ],
)
def test_cli_has_no_component_initialize_key_or_database_override(arguments, capsys):
    with pytest.raises(SystemExit) as rejected:
        main(arguments)
    assert rejected.value.code == 2
    assert not capsys.readouterr().out
