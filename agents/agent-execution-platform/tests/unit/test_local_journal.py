"""Closed original identity, supported profile and nonsecret chain controls."""

import asyncio
import base64
import copy
import hashlib
import io
import json
import os
import selectors
import signal
import subprocess
import sys
import textwrap
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from ai_support.contracts import canonical_json
from ai_support.local_operators.custody import LocalCustody
from ai_support.local_operators.inputs import LocalOperatorError, RuntimeScope
from ai_support.local_operators.journal import (
    ZERO,
    InstallationLocator,
    JournalBinding,
    ObjectVersion,
    document,
    full_scope,
    identity,
    pin_name,
    scope_hash,
    validate_entry,
    validate_head,
    validate_pin,
    validate_record,
)
from ai_support.local_operators.journal_storage import deadline, key, version
from ai_support.login_freshness import PinnedRecoveryGeneration
from ai_support.s3_io import SDKChildOwner


@pytest.fixture
def inert_journal_peer(monkeypatch, tmp_path):
    from tests.fixtures import local_journal as fixture

    class Thread:
        def __init__(self, **_kwargs):
            self.ident = None

        def start(self):
            pass

        def is_alive(self):
            return False

    def server(_address, handler):
        return SimpleNamespace(
            handler=handler,
            socket=object(),
            server_port=0,
            serve_forever=lambda **_kwargs: None,
            server_close=lambda: None,
        )

    monkeypatch.setattr(
        fixture,
        "Issuer",
        lambda _directory: SimpleNamespace(
            path=tmp_path / "unused-ca", issue=lambda **_kwargs: ("unused", "unused", None, None)
        ),
    )
    monkeypatch.setattr(fixture, "ThreadingHTTPServer", server)
    monkeypatch.setattr(
        fixture,
        "ssl",
        SimpleNamespace(
            PROTOCOL_TLS_SERVER=0,
            TLSVersion=fixture.ssl.TLSVersion,
            SSLContext=lambda _protocol: SimpleNamespace(
                load_cert_chain=lambda *_args: None,
                wrap_socket=lambda sock, **_kwargs: sock,
            ),
        ),
    )
    monkeypatch.setattr(
        fixture, "threading", SimpleNamespace(Lock=fixture.threading.Lock, Thread=Thread)
    )
    peer = fixture.JournalPeer(tmp_path)
    try:
        yield peer
    finally:
        peer.close()


@pytest.mark.parametrize(
    ("lengths", "body", "status"),
    [
        (["2"], b"{", 400),
        (["2"], b"", 400),
        ([], b"{}", 400),
        (["2", "2"], b"{}", 400),
        (["0"], b"", 400),
        (["invalid"], b"{}", 400),
        (["16385"], b"{}", 400),
        (["2"], b"{}", 200),
    ],
)
def test_journal_peer_requires_complete_bounded_body(inert_journal_peer, lengths, body, status):
    peer = inert_journal_peer
    handler = object.__new__(peer.server.handler)
    handler.connection = SimpleNamespace(settimeout=lambda _seconds: None)
    handler.path, handler.command = "/journal-fixture/journal/entry", "PUT"
    handler.request_version, handler.requestline = "HTTP/1.1", "PUT /journal/entry HTTP/1.1"
    handler.close_connection = False
    handler.headers = Message()
    handler.headers["Authorization"] = (
        "AWS4-HMAC-SHA256 Credential=" + peer.credentials["access_key_id"] + "/fixture"
    )
    handler.headers["If-None-Match"] = "*"
    for length in lengths:
        handler.headers["Content-Length"] = length
    handler.rfile, handler.wfile = io.BytesIO(body), io.BytesIO()
    handler.respond()
    assert int(handler.wfile.getvalue().split(b" ", 2)[1]) == status
    assert handler.close_connection and b"Connection: close\r\n" in handler.wfile.getvalue()
    if status == 200:
        assert peer.objects["journal/entry"][0][1] == body
    else:
        assert not peer.objects


def test_journal_peer_honors_expect_without_reading_body(inert_journal_peer):
    handler = object.__new__(inert_journal_peer.server.handler)
    handler.raw_requestline = b"PUT /journal/entry HTTP/1.1\r\n"
    handler.rfile = io.BytesIO(b"Expect: 100-continue\r\nContent-Length: 2\r\n\r\n{}")
    handler.wfile = io.BytesIO()
    assert handler.parse_request()
    assert handler.wfile.getvalue() == b"HTTP/1.1 100 Continue\r\n\r\n"
    assert handler.rfile.read() == b"{}"


@pytest.mark.parametrize("cancel", [False, True])
def test_cli_retains_exact_unreaped_owner_and_refuses_result(monkeypatch, capsys, cancel):
    from contextlib import asynccontextmanager
    from threading import Event

    from ai_support.deployment_control import migration_journal
    from ai_support.deployment_control.journal_owner import OriginalJournalCleanupPending
    from ai_support.local_operators import __main__ as cli
    from ai_support.local_operators import original_inputs

    events = []
    cleanup_started = Event()

    class Child:
        attempts = 0

    child = Child()
    children = SDKChildOwner()
    children._unreaped.add(child)

    def reap(exact):
        assert exact is child
        exact.attempts += 1
        cleanup_started.set()
        return exact.attempts >= 3

    monkeypatch.setattr(children, "_reap", reap)
    owner = SimpleNamespace(close=children.close)

    class Witness:
        async def close(self):
            events.append("witness_closed")

    async def attach():
        return SimpleNamespace(record=lambda: {"state": "observed"})

    @asynccontextmanager
    async def factory(**_arguments):
        yield SimpleNamespace(attach_journal=attach)
        raise OriginalJournalCleanupPending(owner)

    monkeypatch.setattr(cli, "protected_read", lambda *_: canonical_json({}))
    monkeypatch.setattr(
        original_inputs,
        "load_journal_migration_inputs",
        lambda _: {
            "cancel_event": Event(),
            "witness": Witness(),
        },
    )
    monkeypatch.setattr(migration_journal, "original_journal_attachment", factory)
    args = SimpleNamespace(
        action="journal-attach", command_file="command", installation_inputs_file="inputs"
    )

    async def execute():
        if not cancel:
            return await cli._journal_execute(args)
        task = asyncio.create_task(cli._journal_execute(args))
        assert await asyncio.to_thread(cleanup_started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        return await task

    with pytest.raises(asyncio.CancelledError if cancel else LocalOperatorError):
        asyncio.run(execute())
    assert child.attempts == 3 and not children._unreaped
    assert events == ["witness_closed"]
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("failed_close", ["witness", "diagnostic"])
def test_cli_unrelated_close_failure_cannot_drop_child_owner(failed_close, capsys, monkeypatch):
    from ai_support.deployment_control.journal_owner import OriginalJournalCleanupPending
    from ai_support.local_operators import __main__ as cli

    events = []

    class Witness:
        async def close(self):
            events.append("witness")
            if failed_close == "witness" and events.count("witness") == 1:
                raise OSError("inert transient close failure")

    class Owner:
        def close(self):
            events.append("child")
            return events.count("child") == 3

    if failed_close == "diagnostic":

        def failed_print(*args, **kwargs):
            raise BrokenPipeError("inert closed diagnostic stream")

        monkeypatch.setattr(cli, "print", failed_print, raising=False)

    with pytest.raises(LocalOperatorError):
        asyncio.run(cli._retain_operator_cleanup(OriginalJournalCleanupPending(Owner()), Witness()))
    assert events[:3] == ["child", "child", "child"]
    assert events[3:] == ["witness"] * (2 if failed_close == "witness" else 1)
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "" if failed_close == "diagnostic" else "Local operator cleanup pending; result withheld.\n"
    )


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_one_shot_cli_signals_retain_cleanup_and_restore_handlers(signum):
    script = textwrap.dedent("""
        import asyncio
        import signal
        from ai_support.local_operators import __main__ as cli
        from ai_support.deployment_control.journal_owner import OriginalJournalCleanupPending

        original = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
        class Owner:
            def __init__(self):
                self.attempts = 0
            def close(self):
                self.attempts += 1
                if self.attempts == 1:
                    print("CLEANING", flush=True)
                if self.attempts == 6:
                    print("REAPED", flush=True)
                    return True
                return False
        class Resolver:
            async def close(self):
                pass
        async def execute(_args):
            try:
                print("READY", flush=True)
                await asyncio.Event().wait()
            finally:
                try:
                    await cli._retain_operator_cleanup(OriginalJournalCleanupPending(Owner()), Resolver())
                except ValueError:
                    pass
        cli._execute = execute
        try:
            asyncio.run(cli._journal_command(None))
        except SystemExit as stopped:
            assert {number: signal.getsignal(number) for number in original} == original
            print("RESTORED", flush=True)
            raise stopped
    """)
    child = None
    try:
        child = subprocess.Popen(
            [sys.executable, "-B", "-c", script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        def line():
            with selectors.DefaultSelector() as selected:
                selected.register(child.stdout, selectors.EVENT_READ)
                assert selected.select(5), "Inert signal control did not progress"
            return child.stdout.readline().strip()

        assert line() == "READY"
        os.kill(child.pid, signum)
        assert line() == "CLEANING"
        os.kill(child.pid, signum)
        output, error = child.communicate(timeout=5)
        assert child.returncode == 128 + signum
        assert output.splitlines() == ["REAPED", "RESTORED"]
        assert error == "Local operator cleanup pending; result withheld.\n"
    finally:
        if child is not None:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)
            child.stdout.close()
            child.stderr.close()


def test_cli_partial_signal_setup_restores_handlers_before_any_command(monkeypatch):
    from ai_support.local_operators import __main__ as cli

    invoked = []
    before = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}

    async def execute(_):
        invoked.append("command")

    async def run():
        loop = asyncio.get_running_loop()
        original = loop.add_signal_handler

        def install(number, *args):
            if number == signal.SIGTERM:
                raise RuntimeError("inert partial setup failure")
            return original(number, *args)

        monkeypatch.setattr(loop, "add_signal_handler", install)
        return await cli._journal_command(None)

    monkeypatch.setattr(cli, "_execute", execute)
    with pytest.raises(RuntimeError, match="inert partial setup failure"):
        asyncio.run(run())
    assert not invoked
    assert {number: signal.getsignal(number) for number in before} == before


def test_cli_closed_text_diagnostic_stream_still_reaps_exact_owner(monkeypatch):
    from ai_support.deployment_control.journal_owner import OriginalJournalCleanupPending
    from ai_support.local_operators import __main__ as cli

    attempts = []

    class Owner:
        def close(self):
            attempts.append("reap")
            return len(attempts) == 3

    class Resolver:
        async def close(self):
            pass

    stream = io.StringIO()
    stream.close()
    with monkeypatch.context() as patch:
        patch.setattr(cli.sys, "stderr", stream)
        with pytest.raises(LocalOperatorError):
            asyncio.run(
                cli._retain_operator_cleanup(OriginalJournalCleanupPending(Owner()), Resolver())
            )
    assert attempts == ["reap", "reap", "reap"]


def test_fixture_retains_both_journal_owners_before_dependency_cleanup():
    from tests.fixtures.local_journal import JournalWorld

    events = []

    class Owner:
        def __init__(self, name):
            self.name, self.calls = name, 0

        def close(self):
            self.calls += 1
            events.append(self.name)
            if self.name == "runtime" and self.calls == 1:
                raise OSError("inert reap observation failure")
            return self.calls >= (3 if self.name == "runtime" else 2)

    world = object.__new__(JournalWorld)
    world.runtime, world.operator = Owner("runtime"), Owner("operator")
    world.peer = SimpleNamespace(close=lambda: events.append("peer"))
    world.base = SimpleNamespace(close=lambda: events.append("base"))
    with pytest.raises(AssertionError):
        world.close()
    assert events == ["runtime", "operator", "runtime", "operator", "runtime", "peer", "base"]


@pytest.fixture
def inputs():
    values = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_text()
    )
    profile = next(
        row["value"] for row in values["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    spec = profile["spec"]
    ref = {
        "namespace_ref": "control",
        "secret_name": "journal-reader",
        "key": "credentials",
        "consumer_id": "journal",
    }
    spec["human_access"]["bootstrap_secret_ref"] = {**ref, "secret_name": "bootstrap"}
    spec["services"] = [
        {
            "binding_id": "journal",
            "kind": "object_storage",
            "endpoint": "https://example.invalid",
            "secret_refs": [ref],
            "scope_profile_id": "scope",
            "capability_profile_id": "regular-journal",
            "residency": "local",
        }
    ]
    spec["recovery"]["journal_binding_id"] = "journal"
    raw = canonical_json(profile)
    scope = RuntimeScope.from_profile(
        raw,
        profile["metadata"]["name"],
        spec["configuration_repositories"][0]["environment_id"],
        PinnedRecoveryGeneration("generation"),
    )
    binding = {
        "format": "aep.local-journal-binding.v1",
        "service_binding_id": "journal",
        "bucket": "unit-bucket",
        "bucket_kind": "regular",
        "region": "unit-region",
        "key_prefix": "journal",
        "credential_secret_ref": copy.deepcopy(ref),
        "credential_secret_uid": "credentials-uid",
        "ca_file": "/unit/ca.pem",
        "ca_sha256": "a" * 64,
    }
    return profile, scope, binding


def binding_for(inputs):
    profile, scope, binding = inputs
    return JournalBinding.from_profile(canonical_json(profile), scope, canonical_json(binding))


def test_journal_runtime_profile_needs_no_bootstrap_reference(inputs):
    profile, original, binding = inputs
    profile["spec"]["human_access"]["bootstrap_secret_ref"] = None
    raw = canonical_json(profile)
    scope = RuntimeScope.from_profile(
        raw,
        original.deployment_id,
        original.environment_id,
        PinnedRecoveryGeneration(original.recovery_generation),
    )
    result = JournalBinding.from_profile(raw, scope, canonical_json(binding))
    assert result.raw == canonical_json(binding)
    assert identity(scope) == identity(original)
    assert full_scope(scope)["profile_sha256"] == hashlib.sha256(raw).hexdigest()
    assert scope.profile_sha256 != original.profile_sha256
    with pytest.raises(LocalOperatorError):
        JournalBinding.from_profile(raw, original, canonical_json(binding))


def pin_for(scope, binding):
    values = binding.values()
    return {
        "format": "aep.local-journal-initialization.v1",
        "identity": identity(scope),
        "initialization_id": "original-installation",
        "profile_sha256": scope.profile_sha256,
        "service_binding_id": values["service_binding_id"],
        "endpoint": binding.endpoint,
        "region": values["region"],
        "bucket": values["bucket"],
        "key_prefix": values["key_prefix"],
        "head_key": binding.head_key(scope),
    }


def event_for(scope):
    return {
        "actor": "application_runtime",
        "authority_scope": "platform",
        **identity(scope),
        "operation": "session.login",
        "resource_id": "operator",
        "outcome": "succeeded",
        "epoch": 1,
        "sequence": 1,
        "occurred_at": "2026-12-04T00:00:00+00:00",
        "replay_facts_version": 1,
        "replay_facts": [
            {
                "kind": "totp_consumed",
                "operator_id": "operator",
                "enrollment_id": "enrollment",
                "counter": 123,
            }
        ],
    }


def entry_for(scope):
    event = event_for(scope)
    return {
        "format": "aep.local-journal-entry.v1",
        "scope": full_scope(scope),
        "sequence": 1,
        "previous_sha256": ZERO,
        "event_sha256": hashlib.sha256(canonical_json([ZERO, event])).hexdigest(),
        "record": event,
        "previous_entry": None,
    }


def genesis_for(scope, binding):
    return {
        "format": "aep.local-journal-head.v1",
        "scope": full_scope(scope),
        "initialization_pin": pin_for(scope, binding),
        "revision": 1,
        "phase": "publishing",
        "sequence": 0,
        "event_sha256": ZERO,
        "entry": None,
        "freeze_id": None,
    }


def test_stable_identity_excludes_profile_and_storage(inputs):
    _, scope, _ = inputs
    changed = replace(scope, profile_sha256="f" * 64, namespace="other-control")
    assert scope_hash(changed) == scope_hash(scope)
    assert pin_name(changed) == pin_name(scope)
    assert [len(label) for label in pin_name(scope).split(".")] == [17, 32, 32]
    assert len(pin_name(scope)) == 83
    assert scope_hash(replace(scope, recovery_generation="next")) != scope_hash(scope)


@pytest.mark.parametrize(
    "change",
    [
        "missing_kind",
        "filesystem",
        "other_kind",
        "wrong_selected",
        "duplicate",
        "wrong_type",
        "foreign_secret",
        "foreign_namespace",
        "extra",
        "unqualified_profile",
    ],
)
def test_binding_refuses_wrong_authority_and_profile_before_io(inputs, change):
    profile, scope, values = copy.deepcopy(inputs)
    if change == "missing_kind":
        del values["bucket_kind"]
    elif change in ("filesystem", "other_kind"):
        values["bucket_kind"] = change
    elif change == "wrong_selected":
        profile["spec"]["recovery"]["journal_binding_id"] = "other"
    elif change == "duplicate":
        profile["spec"]["services"].append(copy.deepcopy(profile["spec"]["services"][0]))
    elif change == "wrong_type":
        profile["spec"]["services"][0]["kind"] = "model"
    elif change == "foreign_secret":
        values["credential_secret_ref"]["secret_name"] = "other"
    elif change == "foreign_namespace":
        values["credential_secret_ref"]["namespace_ref"] = "data"
    elif change == "extra":
        values["endpoint"] = "https://override.invalid"
    else:
        scope = replace(scope, profile_sha256="f" * 64)
    raw = canonical_json(profile)
    if change != "unqualified_profile":
        scope = replace(scope, profile_sha256=hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError):
        JournalBinding.from_profile(raw, scope, canonical_json(values))


@pytest.mark.parametrize(
    "field",
    [
        "profile_sha256",
        "service_binding_id",
        "endpoint",
        "bucket",
        "region",
        "key_prefix",
        "head_key",
        "identity",
    ],
)
def test_original_pin_forbids_relocation(inputs, field):
    _, scope, _ = inputs
    binding = binding_for(inputs)
    pin = pin_for(scope, binding)
    validate_pin(canonical_json(pin), scope, binding)
    pin[field] = (
        {**identity(scope), "recovery_generation": "other"} if field == "identity" else "other"
    )
    with pytest.raises(LocalOperatorError):
        validate_pin(canonical_json(pin), scope, binding)


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_facts",
        "unknown_fact",
        "extra_secret",
        "counter_bool",
        "counter_overflow",
        "counter_negative",
        "wrong_resource",
        "wrong_generation",
        "wrong_scope",
        "extra_event",
        "nul",
        "wrong_operation",
        "extra_fact",
    ],
)
def test_replay_record_refuses_historical_or_unbound_fact(inputs, mutation):
    _, scope, _ = inputs
    value = event_for(scope)
    validate_record(value, scope, 1)
    if mutation == "missing_facts":
        del value["replay_facts_version"]
    elif mutation == "unknown_fact":
        value["replay_facts"][0]["kind"] = "imagined"
    elif mutation == "extra_secret":
        value["replay_facts"][0]["material"] = "not-a-secret-unit-value"
    elif mutation.startswith("counter_"):
        value["replay_facts"][0]["counter"] = {
            "counter_bool": True,
            "counter_overflow": 9007199254740992,
            "counter_negative": -1,
        }[mutation]
    elif mutation == "wrong_resource":
        value["resource_id"] = "other"
    elif mutation == "wrong_generation":
        value["recovery_generation"] = "other"
    elif mutation == "wrong_scope":
        value["authority_scope"] = "tenant"
    elif mutation == "extra_event":
        value["extra"] = 1
    elif mutation == "nul":
        value["actor"] = "a\x00b"
    elif mutation == "wrong_operation":
        value["operation"] = "factor.result"
    else:
        value["replay_facts"].append(copy.deepcopy(value["replay_facts"][0]))
    with pytest.raises(ValueError):
        validate_record(value, scope, 1)


@pytest.mark.parametrize("mutation", ["digest", "gap", "previous", "duplicate_sequence", "extra"])
def test_entry_requires_exact_canonical_hash_and_predecessor(inputs, mutation):
    _, scope, _ = inputs
    binding = binding_for(inputs)
    value = entry_for(scope)
    validate_entry(canonical_json(value), scope, binding, 1)
    if mutation == "digest":
        value["record"]["replay_facts"][0]["counter"] += 1
    elif mutation == "gap":
        value["sequence"] = 2
    elif mutation == "previous":
        value["previous_sha256"] = "f" * 64
    elif mutation == "duplicate_sequence":
        value["record"]["sequence"] = 2
    else:
        value["secret"] = "unit"
    with pytest.raises(ValueError):
        validate_entry(canonical_json(value), scope, binding, 1)


@pytest.mark.parametrize(
    "mutation", ["revision", "rollback", "phase", "thaw", "pin", "entry", "null_version"]
)
def test_head_is_monotonic_closed_and_exactly_pinned(inputs, mutation):
    _, scope, _ = inputs
    binding = binding_for(inputs)
    value = genesis_for(scope, binding)
    pin = copy.deepcopy(value["initialization_pin"])
    validate_head(canonical_json(value), scope, binding, pin)
    if mutation == "revision":
        value["revision"] = True
    elif mutation == "rollback":
        value["revision"] = 0
    elif mutation == "phase":
        value["phase"] = "opening"
    elif mutation == "thaw":
        value["freeze_id"] = "previous-freeze"
    elif mutation == "pin":
        value["initialization_pin"]["initialization_id"] = "replacement"
    elif mutation == "entry":
        value["entry"] = {}
    else:
        value.update(
            sequence=1,
            revision=2,
            entry={
                "key": binding.entry_key(scope, 1),
                "version_id": "null",
                "sha256": "a" * 64,
                "bytes": 1,
            },
        )
    with pytest.raises(ValueError):
        validate_head(canonical_json(value), scope, binding, pin)


@pytest.mark.parametrize(
    "raw", [b'{"a":1,"a":1}', b'{"a":NaN}', b'{"a":1} ', b'{"a":1,"b":2}', b'{"a":"\\u0000"}']
)
def test_exact_canonical_record_rejects_duplicates_noncanonical_and_controls(raw):
    with pytest.raises(ValueError):
        document(raw, {"a"})


@pytest.mark.parametrize("value", ["null", "", "a\nb", True, "a" * 1025])
def test_null_or_unsafe_version_never_becomes_exact_observation(value):
    with pytest.raises(ValueError):
        version(value)


def test_read_only_locator_requires_original_runtime_and_genesis(inputs, tmp_path):
    _, scope, _ = inputs
    binding = binding_for(inputs)
    values = {
        "format": "aep.local-journal-installation.v1",
        "identity": identity(scope),
        "kubernetes_api_origin": "https://example.invalid",
        "namespace": scope.namespace,
        "pin_uid": "original",
        "pin_sha256": "a" * 64,
        "genesis_head": {
            "key": binding.head_key(scope),
            "version_id": "genesis",
            "sha256": "b" * 64,
            "bytes": 2,
        },
    }
    path = tmp_path / "installation"
    path.write_bytes(canonical_json(values))
    path.chmod(0o600)
    custody = LocalCustody(
        SimpleNamespace(
            _config=SimpleNamespace(
                api_origin=values["kubernetes_api_origin"], namespace=scope.namespace
            )
        )
    )
    assert InstallationLocator.from_file(path, scope, binding, custody).values() == values
    custody.resolver._config.api_origin = "https://redirect.invalid"
    with pytest.raises(ValueError):
        InstallationLocator.from_file(path, scope, binding, custody)
    with pytest.raises(ValueError):
        InstallationLocator.from_file(tmp_path / "absent", scope, binding, custody)


def test_full_hash_secret_name_passes_actual_custody_parser_and_wrong_name_fails(inputs, tmp_path):
    _, scope, _ = inputs
    token = tmp_path / "token"
    token.write_text("unit-only")
    token.chmod(0o600)
    requested = []

    def respond(request):
        requested.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "apiVersion": "v1",
                "kind": "Secret",
                "type": "Opaque",
                "immutable": True,
                "metadata": {
                    "name": pin_name(scope),
                    "namespace": scope.namespace,
                    "uid": "original",
                },
                "data": {"initialization.json": base64.b64encode(b"{}").decode()},
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            resolver = SimpleNamespace(
                _closed=False,
                _client=client,
                _config=SimpleNamespace(
                    api_origin="https://example.invalid",
                    namespace=scope.namespace,
                    token_file=token,
                ),
            )
            custody = LocalCustody(resolver)
            async with custody.observe(
                pin_name(scope), "initialization.json", expected_uid="original"
            ) as material:
                assert material.reveal() == b"{}"
            with pytest.raises(ValueError):
                async with custody.observe("other", "initialization.json", expected_uid="original"):
                    pytest.fail("A different name cannot supply the deterministic pin")

    asyncio.run(run())
    assert requested[0].endswith("/" + pin_name(scope))


@pytest.mark.parametrize(
    "value",
    [
        datetime.now(),
        datetime.now(UTC) - timedelta(seconds=1),
        datetime.now(UTC) + timedelta(hours=1),
    ],
)
def test_deadline_refuses_unbounded_or_naive_dispatch(value):
    with pytest.raises(ValueError):
        deadline(value)


def test_no_unconditional_or_arbitrary_worker_command():
    with pytest.raises(ValueError):
        SDKChildOwner().run("arbitrary.module", {}, 1)
    for invalid in ("other/head", "journal/../head", "journal//%2f"):
        with pytest.raises(ValueError):
            key(invalid, "journal")
    with pytest.raises(ValueError):
        ObjectVersion.parse(
            {"key": "wrong", "version_id": "v", "sha256": "a" * 64, "bytes": 1}, "journal/head"
        )


@pytest.mark.parametrize("mode", ["cancel", "deadline", "late_cancel", "normal", "legacy"])
def test_sdk_child_cancellation_reaps_exact_real_process(monkeypatch, mode):
    """Inert real child tests process ownership; it supplies no product observation."""
    import threading
    import time

    from ai_support import s3_io

    cancel, launched = threading.Event(), threading.Event()
    original, children = subprocess.Popen, []
    script = "import sys,time; sys.stdin.buffer.read(); time.sleep(60)"
    if mode in {"late_cancel", "normal", "legacy"}:
        script = 'import sys; sys.stdin.buffer.read(); sys.stdout.buffer.write(b"inert-control")'

    def launch(argv, **kwargs):
        assert argv[1:] == ["-I", "-B", "-m", "ai_support.local_operators.journal_storage"]
        child = original([argv[0], "-I", "-B", "-c", script], **kwargs)
        children.append(child)
        if mode == "late_cancel":
            communicate = child.communicate

            def finish(*args, **options):
                result = communicate(*args, **options)
                cancel.set()
                return result

            child.communicate = finish
        launched.set()
        return child

    monkeypatch.setattr(s3_io.subprocess, "Popen", launch)
    helper = None
    if mode == "cancel":

        def cancel_after_launch():
            if launched.wait(5):
                cancel.set()

        helper = threading.Thread(target=cancel_after_launch)
        helper.start()
    owner = SDKChildOwner()
    started = time.monotonic()
    try:
        result = owner.run(
            "ai_support.local_operators.journal_storage",
            {},
            started + (0.25 if mode == "deadline" else 5),
            cancel_event=None if mode == "legacy" else cancel,
        )
        assert result.local_quiescent and not owner._unreaped
        assert result.output == (b"inert-control" if mode in {"normal", "legacy"} else None)
        assert time.monotonic() - started < 3
        assert len(children) == 1 and children[0].poll() is not None
        with pytest.raises(ProcessLookupError):
            os.kill(children[0].pid, 0)
        assert children[0].stdin.closed and children[0].stdout.closed
    finally:
        cancel.set()
        if helper:
            helper.join(5)
            assert not helper.is_alive()
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)
        assert owner.close()


def test_sdk_cancelled_child_retained_when_cleanup_is_unconfirmed(monkeypatch):
    import threading
    import time

    from ai_support import s3_io

    original, children = subprocess.Popen, []
    event = threading.Event()

    def launch(argv, **kwargs):
        child = original([argv[0], "-I", "-B", "-c", "import time; time.sleep(60)"], **kwargs)
        children.append(child)
        event.set()
        return child

    owner = SDKChildOwner()
    reap = owner._reap
    monkeypatch.setattr(s3_io.subprocess, "Popen", launch)
    monkeypatch.setattr(owner, "_reap", lambda _child: False)
    try:
        result = owner.run(
            "ai_support.local_operators.journal_storage",
            {},
            time.monotonic() + 5,
            cancel_event=event,
        )
        assert result.output is None and not result.local_quiescent
        assert owner._unreaped == set(children) and len(children) == 1
        assert children[0].poll() is None
    finally:
        monkeypatch.setattr(owner, "_reap", reap)
        assert owner.close() and not owner._unreaped
        for child in children:
            assert child.poll() is not None
            with pytest.raises(ProcessLookupError):
                os.kill(child.pid, 0)


def test_sdk_pre_cancelled_child_has_no_launch(monkeypatch):
    import threading
    import time

    event = threading.Event()
    event.set()
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: pytest.fail("cancelled launch"))
    result = SDKChildOwner().run(
        "ai_support.local_operators.journal_storage", {}, time.monotonic() + 1, cancel_event=event
    )
    assert result.output is None and result.local_quiescent
