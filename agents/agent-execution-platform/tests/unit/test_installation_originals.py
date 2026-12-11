"""Reviewed-original preflight decisions; native signature/TLS proof is separate."""

import asyncio
import dataclasses
import inspect
import threading
from time import monotonic
from types import SimpleNamespace

import httpx
import pytest
from tests.unit import test_configuration_evidence as retention_tests
from tests.unit import test_configuration_review_evidence as review_tests
from tests.unit import test_configuration_review_reader as reader_tests
from tests.unit.test_configuration_review_reader import arguments
from tests.unit.test_configuration_review_reader import ca as ca
from tests.unit.test_installation_inputs import original as original

from ai_support import configuration_review as policy
from ai_support import configuration_review_reader as reader
from ai_support.configuration_review_evidence import MergedConfigurationReviewObservation
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_originals as owner
from ai_support.deployment_control.configuration_review_join import join_configuration_review
from ai_support.deployment_control.installation_inputs import (
    InstallationHistoryInput,
    InstallationReviewInputs,
    InstallationVerifier,
    _digest,
)
from ai_support.deployment_control.installation_verification import (
    ProductPreviewSelection,
    VerifiedInstallationOriginals,
)
from ai_support.http_client_custody import AsyncClientOwner


@pytest.fixture
def preflight(original, tmp_path):
    """Bounded unit-only originals; never cryptographic or provider qualification."""
    model = retention_tests.inputs()
    assembled, observation = retention_tests.observations(model)
    source = model["assembly_inputs"]
    original = dataclasses.replace(
        original,
        **{
            name: source[name]
            for name in (
                "raw_revision",
                "raw_payload",
                "raw_manifest",
                "expected_repository_binding_id",
                "expected_environment_id",
                "expected_deployment_id",
            )
        },
    )
    observed_values = vars(observation).copy()
    observed_values.update(
        input_sha256=(),
        target_base_commit_sha="1" * 40,
        review_base_commit_sha="2" * 40,
        counted_approvals=(("10", "111"),),
    )
    observation = MergedConfigurationReviewObservation(**observed_values)
    review_values = dict(model["review_inputs"])
    del review_values["raw_manifest"]
    review_values["review_evidence_id"] = model["review_evidence_id"]
    review_values["raw_reader_secret_ref"] = b'{"private":"reader-secret-reference"}'
    review = InstallationReviewInputs(**review_values)
    tool = tmp_path / "verifier-source"
    tool.write_bytes(b"unit-verifier-never-executed")
    target = tmp_path / "private"
    target.mkdir(mode=0o700)
    selection = ProductPreviewSelection("product", (("product", b"{}"),), b"[]", b"[]", b"{}")
    content = VerifiedInstallationOriginals(
        b"{}",
        original.raw_plan,
        original.deployment_catalog_bytes,
        b"{}",
        b"{}",
        b"chart",
        (),
        b"metadata",
        "chart:product",
        assembled.configuration.payload_sha256,
        _digest(original.raw_manifest),
        assembled,
    )
    kwargs = dict(
        original_inputs=original,
        selection=selection,
        review_inputs=review,
        verifier=InstallationVerifier(tool, _digest(tool.read_bytes())),
        private_directory=target,
        cancel_event=threading.Event(),
    )
    return SimpleNamespace(kwargs=kwargs, content=content, observation=observation, model=model)


def stub_observations(monkeypatch, preflight):
    calls = []

    def verify(original, selection, cosign, *, cancel_event):
        assert cosign == preflight.kwargs["private_directory"] / "cosign"
        assert _digest(cosign.read_bytes()) == preflight.kwargs["verifier"].cosign_sha256
        calls.append("content")
        return preflight.content

    async def review(**arguments):
        assert arguments["raw_manifest"] == preflight.kwargs["original_inputs"].raw_manifest
        assert "review_evidence_id" not in arguments
        calls.append("review")
        return preflight.observation

    monkeypatch.setattr(owner, "_verify_installation_originals", verify)
    monkeypatch.setattr(owner, "read_configuration_review_evidence", review)
    return calls


def test_preflight_returns_immutable_correspondence_and_exact_nonsecret_digests(
    preflight, monkeypatch
):
    calls = stub_observations(monkeypatch, preflight)
    result = asyncio.run(owner.review_installation_originals(**preflight.kwargs))
    assert calls == ["content", "review"]
    assert result.content is preflight.content
    assert result.review.evidence_digest == preflight.observation.evidence_digest
    assert not hasattr(result.review, "evidence_bytes")
    assert not hasattr(result, "qualified_for_apply")
    assert result.started_at <= result.completed_at
    digests = dict(result.input_sha256)
    original, review = preflight.kwargs["original_inputs"], preflight.kwargs["review_inputs"]
    assert digests["original.raw_revision"] == _digest(original.raw_revision)
    assert digests["original.raw_plan"] == _digest(original.raw_plan)
    assert digests["original.raw_global_budget_policy"] == _digest(
        original.raw_global_budget_policy
    )
    assert digests["selection.values_by_release.product"] == _digest(b"{}")
    assert digests["selection.retained_worker_builds"] == _digest(b"[]")
    assert digests["review.raw_reader_secret_ref"] == _digest(review.raw_reader_secret_ref)
    assert digests["verifier.cosign"] == preflight.kwargs["verifier"].cosign_sha256
    assert "review.reader_credential" not in digests
    assert not any(name.endswith("_root") for name in digests)
    assert review.reader_credential.decode() not in repr(result)
    assert review.raw_reader_secret_ref not in (result.review.intent_bytes, result.content.profile)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.review.merge_commit_sha = "0" * 40

    preflight.kwargs["original_inputs"] = dataclasses.replace(
        original, raw_global_budget_policy=b"changed-private-global-policy"
    )
    fresh_directory = preflight.kwargs["private_directory"].parent / "changed-global-private"
    fresh_directory.mkdir(mode=0o700)
    preflight.kwargs["private_directory"] = fresh_directory
    changed = asyncio.run(owner.review_installation_originals(**preflight.kwargs))
    changed_digests = dict(changed.input_sha256)
    assert changed_digests.pop("original.raw_global_budget_policy") == _digest(
        b"changed-private-global-policy"
    )
    digests.pop("original.raw_global_budget_policy")
    assert changed_digests == digests


@pytest.mark.parametrize("case", ["project", "wrong-deployment", "wrong-environment", "selector"])
def test_non_deployment_or_mismatched_scope_refuses_before_io(preflight, monkeypatch, case):
    calls = stub_observations(monkeypatch, preflight)
    review = preflight.kwargs["review_inputs"]
    scope = strict_json(review.raw_expected_review_scope)
    if case == "project":
        scope = {"kind": "project", "tenant_id": "tenant", "application_project_id": "project"}
    elif case == "wrong-deployment":
        scope["deployment_id"] = "other"
    elif case == "wrong-environment":
        scope["environment_id"] = "other"
    else:
        review = dataclasses.replace(review, expected_repository_binding_id="other")
    preflight.kwargs["review_inputs"] = dataclasses.replace(
        review, raw_expected_review_scope=canonical_json(scope)
    )
    with pytest.raises(ValueError, match="^installation_originals_rejected$"):
        asyncio.run(owner.review_installation_originals(**preflight.kwargs))
    assert calls == [] and not tuple(preflight.kwargs["private_directory"].iterdir())


@pytest.mark.parametrize(
    "case",
    [
        "mutable-map",
        "oversize-map",
        "mutable-review",
        "credential",
        "tls-pin",
        "tool-pin",
        "preverified",
        "timeout",
    ],
)
def test_closed_bounded_original_inputs_refuse_before_observation(preflight, monkeypatch, case):
    calls = stub_observations(monkeypatch, preflight)
    if case in {"mutable-map", "oversize-map"}:
        preflight.kwargs["original_inputs"] = dataclasses.replace(
            preflight.kwargs["original_inputs"],
            payload_paths=[] if case == "mutable-map" else (("key", "x" * 4097),),
        )
    elif case in {"mutable-review", "credential", "tls-pin"}:
        values = (
            {"raw_policy": bytearray(b"{}")}
            if case == "mutable-review"
            else {"reader_credential": b"private\nvalue"}
            if case == "credential"
            else {"expected_tls_ca_sha256": "0" * 64}
        )
        preflight.kwargs["review_inputs"] = dataclasses.replace(
            preflight.kwargs["review_inputs"], **values
        )
    elif case == "tool-pin":
        preflight.kwargs["verifier"] = dataclasses.replace(
            preflight.kwargs["verifier"], cosign_sha256="0" * 64
        )
    elif case == "timeout":
        preflight.kwargs["timeout_seconds"] = True
    else:
        preflight.kwargs["original_inputs"] = {"verified": True}
    with pytest.raises(ValueError, match="^installation_originals_rejected$"):
        asyncio.run(owner.review_installation_originals(**preflight.kwargs))
    assert calls == [] and not tuple(preflight.kwargs["private_directory"].iterdir())


@pytest.mark.parametrize(
    "field",
    [
        "review_evidence_id",
        "repository_binding_id",
        "deployment_id",
        "environment_id",
        "application_directory",
        "review_request_id",
    ],
)
def test_canonical_join_retains_each_independently_selected_identity(preflight, field):
    args = preflight.model
    assembly, observed = retention_tests.observations(args)
    _, _, blobs, semantic, _ = retention_tests.owner._snapshot(
        args["operation_id"],
        args["review_evidence_id"],
        args["evidence_artifact_id"],
        args["assembly_inputs"],
        args["review_inputs"],
    )
    expected = {
        key: semantic[key]
        for key in (
            "review_evidence_id",
            "repository_binding_id",
            "deployment_id",
            "environment_id",
            "application_directory",
            "review_request_id",
        )
    }
    kwargs = dict(
        raw_revision=blobs["raw_revision"],
        raw_manifest=blobs["raw_manifest"],
        raw_expected_review_scope=blobs["raw_expected_review_scope"],
        expected=expected,
    )
    join_configuration_review(assembly, observed, **kwargs)
    expected[field] = "different"
    with pytest.raises(ValueError, match="correspondence rejected"):
        join_configuration_review(assembly, observed, **kwargs)


def test_reader_close_failure_retains_actual_client_for_cleanup(ca, monkeypatch):
    args = arguments(ca)
    original_close = httpx.AsyncClient.__aexit__
    retained = []

    async def fail(client, *args):
        retained.append(client)
        raise RuntimeError("private-reader-close-detail")

    monkeypatch.setattr(httpx.AsyncClient, "__aexit__", fail)

    async def exercise():
        inputs = policy._inputs(
            **{
                name: value
                for name, value in args.items()
                if name not in {"reader_credential", "tls_ca_pem", "review_request_id"}
            }
        )
        try:
            with pytest.raises(RuntimeError) as caught:
                async with reader._connection(inputs, args["reader_credential"], ca):
                    pass
            assert getattr(caught.value, "owner", None) is not None
            assert caught.value.owner.client is retained[0]
            assert str(caught.value) == "configuration_review_cleanup_unconfirmed"
        finally:
            for client in retained:
                await original_close(client)

    asyncio.run(exercise())


@pytest.mark.parametrize("wrapper", ["policy", "merged", "preflight", "retention"])
@pytest.mark.parametrize("read_error", [False, True])
def test_public_wrappers_preserve_client_cleanup_custody(
    preflight, ca, monkeypatch, wrapper, read_error
):
    actual_client = httpx.AsyncClient
    original_close = actual_client.__aexit__
    clients = []

    async def fail_close(client, *args):
        clients.append(client)
        raise ValueError("private-response-and-credential-detail")

    monkeypatch.setattr(actual_client, "__aexit__", fail_close)
    if wrapper == "policy":
        args = reader_tests.arguments(ca)
        data = reader_tests.api_data()
        reader_tests.install_transport(
            monkeypatch,
            lambda request: (
                httpx.Response(500, content=b"private-body" + args["reader_credential"])
                if read_error
                else reader_tests.wire(data, "gitlab")(request)
            ),
        )

        def call():
            return reader.read_configuration_review(**args)
    else:
        args, data, _ = review_tests.fixture_data(ca)
        args["prior_desired_commit_sha"] = None
        transform = (
            (lambda *_: httpx.Response(500, content=b"private-body" + args["reader_credential"]))
            if read_error
            else None
        )
        review_tests.serve(monkeypatch, data, transform)
        if wrapper == "merged":

            def call():
                return review_tests.owner.read_configuration_review_evidence(**args)
        elif wrapper == "preflight":
            source = preflight.kwargs["original_inputs"]
            preflight.kwargs["original_inputs"] = dataclasses.replace(
                source,
                **{
                    name: args[name]
                    for name in (
                        "raw_manifest",
                        "expected_repository_binding_id",
                        "expected_environment_id",
                        "expected_deployment_id",
                    )
                },
            )
            preflight.kwargs["review_inputs"] = InstallationReviewInputs(
                **{name: value for name, value in args.items() if name != "raw_manifest"},
                review_evidence_id="review",
            )
            monkeypatch.setattr(
                owner, "_verify_installation_originals", lambda *a, **k: preflight.content
            )

            def call():
                return owner.review_installation_originals(**preflight.kwargs)
        else:
            model, store = retention_tests.inputs(), retention_tests.Store()
            model["review_inputs"] = args
            model["assembly_inputs"].update(
                {
                    name: args[name]
                    for name in (
                        "raw_manifest",
                        "expected_repository_binding_id",
                        "expected_environment_id",
                        "expected_deployment_id",
                    )
                }
            )
            monkeypatch.setattr(
                retention_tests.owner,
                "verify_and_assemble_configuration",
                lambda **_: preflight.content.assembly,
            )

            def call():
                return retention_tests.owner.retain_configuration_evidence(
                    store, retention_tests.binding(), **model, cancel_event=threading.Event()
                )

    async def exercise():
        with pytest.raises(reader.ReviewCleanupPending) as caught:
            await call()
        retained = caught.value.owner
        assert retained.client is clients[0] and not retained.quiet
        assert str(caught.value) == "configuration_review_cleanup_unconfirmed"
        assert "private" not in str(caught.value) and args["reader_credential"].decode() not in str(
            caught.value
        )
        assert repr(retained) == "<PrivateAsyncClient>"
        failed_task = retained.task
        try:
            monkeypatch.setattr(actual_client, "__aexit__", original_close)
            assert await retained.close() is False and not retained.quiet
            assert retained.task is failed_task and clients == [retained.client]
        finally:
            # Test-owned cleanup is not proof of product recovery after failure.
            await original_close(retained.client)

    asyncio.run(exercise())


def test_reader_repeated_cancellation_joins_actual_close(ca, monkeypatch):
    original_close = httpx.AsyncClient.__aexit__
    clients = []

    async def exercise():
        entered, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def close(client, *args):
            clients.append(client)
            entered.set()
            await release.wait()
            await original_close(client, *args)
            finished.set()

        monkeypatch.setattr(httpx.AsyncClient, "__aexit__", close)
        args = arguments(ca)
        inputs = policy._inputs(
            **{
                name: value
                for name, value in args.items()
                if name
                not in {
                    "reader_credential",
                    "tls_ca_pem",
                    "review_request_id",
                }
            }
        )

        async def read():
            async with reader._connection(inputs, args["reader_credential"], ca):
                pass

        task = asyncio.create_task(read())
        try:
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done() and not finished.is_set()
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        assert finished.is_set() and len(clients) == 1 and clients[0].is_closed

    asyncio.run(exercise())


def test_bounded_cleanup_retains_pending_task_and_recovery_joins_it(monkeypatch):
    original_close = httpx.AsyncClient.__aexit__
    monkeypatch.setattr(reader, "_CLEANUP_SECONDS", 0.01)

    async def exercise():
        release = asyncio.Event()
        closes = []

        async def close(client, *args):
            closes.append(client)
            await release.wait()
            await original_close(client, *args)

        monkeypatch.setattr(httpx.AsyncClient, "__aexit__", close)
        client = httpx.AsyncClient(trust_env=False)
        await client.__aenter__()
        retained = AsyncClientOwner(client, cleanup_seconds=reader._CLEANUP_SECONDS)
        assert await retained.close() is False
        pending = retained.task
        assert not pending.done() and not retained.quiet
        release.set()
        await asyncio.wait_for(pending, 2)
        assert await retained.close() is True
        assert retained.task is pending and closes == [client] and client.is_closed

    asyncio.run(exercise())


def test_failed_actual_pool_close_never_becomes_quiet_by_retrying_empty_pool():
    """Actual HTTPX/httpcore pool; one declared failing connection close boundary."""

    class Connection:
        def __init__(self):
            self.closed, self.fail, self.calls = False, True, 0

        async def aclose(self):
            self.calls += 1
            if self.fail:
                raise OSError("controlled-connection-close-failure")
            self.closed = True

    async def exercise():
        connection = Connection()
        client = httpx.AsyncClient(trust_env=False)
        await client.__aenter__()
        pool = client._transport._pool
        pool._connections.append(connection)
        retained = AsyncClientOwner(client, cleanup_seconds=reader._CLEANUP_SECONDS)
        try:
            assert await retained.close() is False
            original_task = retained.task
            assert not connection.closed and not pool._connections and client.is_closed
            assert await retained.close() is False
            assert retained.task is original_task and not retained.quiet and connection.calls == 1
        finally:
            # Test-owned cleanup, never evidence that the product recovered custody.
            connection.fail = False
            await connection.aclose()

    asyncio.run(exercise())


def test_cancelled_cleanup_task_is_retained_without_restarting_close(monkeypatch):
    original_close = httpx.AsyncClient.__aexit__
    monkeypatch.setattr(reader, "_CLEANUP_SECONDS", 0.01)

    async def exercise():
        release = asyncio.Event()
        closes = []

        async def close(client, *args):
            closes.append(client)
            await release.wait()
            await original_close(client, *args)

        monkeypatch.setattr(httpx.AsyncClient, "__aexit__", close)
        client = httpx.AsyncClient(trust_env=False)
        await client.__aenter__()
        retained = AsyncClientOwner(client, cleanup_seconds=reader._CLEANUP_SECONDS)
        try:
            assert await retained.close() is False
            original_task = retained.task
            assert not original_task.done()
            original_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await original_task
            release.set()
            assert await retained.close() is False
            assert retained.task is original_task and not retained.quiet and closes == [client]
        finally:
            # Test-owned cleanup, never evidence that the product recovered custody.
            await original_close(client)

    asyncio.run(exercise())


def test_expired_preflight_never_starts_a_verifier_worker(monkeypatch):
    calls = []
    monkeypatch.setattr(owner, "_verify_installation_originals", lambda *a, **k: calls.append(True))
    with pytest.raises(ValueError, match="deadline"):
        asyncio.run(
            owner._joined_verification(None, None, None, threading.Event(), monotonic() - 1)
        )
    assert calls == []


def test_retained_history_digests_capture_all_original_signature_material(preflight, monkeypatch):
    history = InstallationHistoryInput(b"history-manifest", b"detached", b"public-key", b"bundle")
    key = _digest(history.raw_manifest)
    preflight.kwargs["original_inputs"] = dataclasses.replace(
        preflight.kwargs["original_inputs"], historical_manifest_inputs=((key, history),)
    )
    stub_observations(monkeypatch, preflight)
    result = asyncio.run(owner.review_installation_originals(**preflight.kwargs))
    digests = dict(result.input_sha256)
    for field in dataclasses.fields(history):
        assert digests["original.historical_manifest_inputs." + key + "." + field.name] == _digest(
            getattr(history, field.name)
        )


@pytest.mark.parametrize("operation", ["verification", "review"])
def test_task_creation_failure_closes_unstarted_coroutine(preflight, monkeypatch, operation):
    pending = []

    def refuse(coroutine):
        pending.append(coroutine)
        raise RuntimeError("controlled-task-allocation-failure")

    async def exercise():
        with monkeypatch.context() as patch:
            patch.setattr(asyncio, "create_task", refuse)
            with pytest.raises(RuntimeError, match="controlled-task-allocation-failure"):
                if operation == "verification":
                    await owner._joined_verification(
                        None, None, None, threading.Event(), monotonic() + 5
                    )
                else:
                    arguments = owner._review_inputs(
                        preflight.kwargs["review_inputs"], preflight.kwargs["original_inputs"]
                    )
                    await owner._joined_review(arguments, threading.Event(), monotonic() + 5)

    asyncio.run(exercise())
    assert len(pending) == 1 and inspect.getcoroutinestate(pending[0]) == inspect.CORO_CLOSED


def test_preflight_repeated_cancellation_joins_actual_reader_close(preflight, ca, monkeypatch):
    actual_client = httpx.AsyncClient
    original_close = actual_client.__aexit__
    args, data, _ = review_tests.fixture_data(ca)
    args["prior_desired_commit_sha"] = None
    review_tests.serve(monkeypatch, data)
    preflight.kwargs["original_inputs"] = dataclasses.replace(
        preflight.kwargs["original_inputs"],
        **{
            name: args[name]
            for name in (
                "raw_manifest",
                "expected_repository_binding_id",
                "expected_environment_id",
                "expected_deployment_id",
            )
        },
    )
    preflight.kwargs["review_inputs"] = InstallationReviewInputs(
        **{name: value for name, value in args.items() if name != "raw_manifest"},
        review_evidence_id="review",
    )
    monkeypatch.setattr(owner, "_verify_installation_originals", lambda *a, **k: preflight.content)

    async def exercise():
        entered, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
        clients = []

        async def close(client, *args):
            clients.append(client)
            entered.set()
            await release.wait()
            await original_close(client, *args)
            finished.set()

        monkeypatch.setattr(actual_client, "__aexit__", close)
        task = asyncio.create_task(owner.review_installation_originals(**preflight.kwargs))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done() and not finished.is_set()
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        assert finished.is_set() and len(clients) == 1 and clients[0].is_closed

    asyncio.run(exercise())
