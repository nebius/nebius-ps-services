"""Real catalog command process through original TLS, custody and SQL owners.

The default interpreter proves the ordinary isolated source-test process only.
AEP_TEST_CATALOG_GATEWAY_PYTHON selects an explicit installed-wheel interpreter
for a separately frozen installed-origin trial owned by the invoking verifier.
No fixture invokes the executor or performs a product transition for the child.
"""

import asyncio
import copy
import os
import secrets
import signal
import sys
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from tests.fixtures.lifecycle_identity import protected
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material
from tests.integration.backend.test_credential_connections import observe_owned
from tests.integration.backend.test_model_catalog_admission import check
from tests.integration.backend.test_model_catalog_delivery import staged_candidate, states
from tests.integration.backend.test_model_catalog_gateway import database as database
from tests.integration.backend.test_model_catalog_gateway import journal, native_trial
from tests.integration.backend.test_model_catalog_gateway import protocol as protocol
from tests.integration.backend.test_model_catalog_transport import catalog, response, target

from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network


def selected_python():
    selected = Path(os.environ.get("AEP_TEST_CATALOG_GATEWAY_PYTHON", sys.executable))
    if not selected.is_absolute() or not selected.is_file() or not os.access(selected, os.X_OK):
        raise AssertionError("Catalog command interpreter must be an absolute executable")
    # Do not resolve a virtualenv's python symlink: that would select the base
    # interpreter and silently change the package origin under test.
    return selected


async def bounded_output(stream):
    result = bytearray()
    exceeded = False
    while chunk := await stream.read(4096):
        if len(result) + len(chunk) > 8192:
            exceeded = True
        if not exceeded:
            result.extend(chunk)
    if exceeded:
        raise AssertionError("Catalog command output exceeded the fixture bound")
    return bytes(result)


class GatewayProcess:
    def __init__(self, process):
        self.process = process
        self.stdout = asyncio.create_task(bounded_output(process.stdout))
        self.stderr = asyncio.create_task(bounded_output(process.stderr))

    async def wait(self, *, timeout=15):
        async with asyncio.timeout(timeout):
            await self.process.wait()
            return await asyncio.shield(asyncio.gather(self.stdout, self.stderr))

    def send_signal(self, value):
        if self.process.returncode is not None:
            raise AssertionError("Catalog command exited before the declared signal")
        self.process.send_signal(value)


async def eventually(predicate, child, *, timeout=15):
    deadline = time.monotonic() + timeout
    while not predicate():
        if child.process.returncode is not None:
            raise AssertionError("Catalog command exited before the required observation")
        if child.stdout.done() and child.stdout.exception() is not None:
            raise AssertionError("Catalog command exceeded its output boundary")
        if child.stderr.done() and child.stderr.exception() is not None:
            raise AssertionError("Catalog command exceeded its output boundary")
        if time.monotonic() >= deadline:
            raise AssertionError("Catalog command observation did not arrive")
        await asyncio.sleep(0.01)


@contextmanager
def command_directory():
    temporary = TemporaryDirectory(prefix="aep-catalog-cli-")
    directory = Path(temporary.name).resolve()
    directory.chmod(0o700)
    observe_owned("catalog-cli-directory-created", directory=str(directory))
    try:
        yield directory
    finally:
        temporary.cleanup()
        assert not directory.exists()
        observe_owned("catalog-cli-directory-absent", directory=str(directory))


@asynccontextmanager
async def running_command(trial, key, *, change=None):
    """Private fixture documents precede spawn and stay unchanged until reaping."""
    with command_directory() as directory:
        documents = {
            "deployment": copy.deepcopy(trial.deployment_document),
            "staging": copy.deepcopy(trial.staging_document),
            "catalog": copy.deepcopy(trial.catalog_document),
        }
        original = trial.gateway_inputs
        custody = original["custody_runtime"]
        settings = {
            "deployment_profile_file": str(directory / "deployment.json"),
            "staging_approvals_file": str(directory / "staging.json"),
            "catalog_approvals_file": str(directory / "catalog.json"),
            "control": {
                "origin": original["control_origin"],
                "certificate_file": str(original["certificate_file"]),
                "key_file": str(original["key_file"]),
                "ca_file": str(original["ca_file"]),
            },
            "custody": {
                "api_origin": custody.api_origin,
                "namespace": custody.namespace,
                "ca_file": str(custody.ca_file),
                "token_file": str(custody.token_file),
            },
            "deployment_id": original["deployment_id"],
            "environment_id": original["environment_id"],
            "registration_id": original["registration_id"],
            "expected_designation_revision": original["expected_designation_revision"],
            "expected_boot_epoch": original["expected_boot_epoch"],
            "poll_interval_seconds": 0.05,
        }
        if change is not None:
            change(documents, settings)
        captured = {}
        for name, document in {**documents, "command": settings}.items():
            path = directory / (name + ".json")
            raw = canonical_json(document)
            protected(path, raw)
            captured[path] = raw
        config = directory / "command.json"
        interpreter = selected_python()
        observe_owned(
            "catalog-cli-api-bound",
            pid=trial.protocol.server.pid,
            directory=str(trial.protocol.directory),
        )
        child = GatewayProcess(
            await asyncio.create_subprocess_exec(
                str(interpreter),
                "-I",
                "-m",
                "ai_support.model_gateway",
                "catalog",
                "--config",
                str(config),
                cwd=directory,
                # No inherited PYTHONPATH, credentials, proxies, SSL overrides,
                # coverage hooks or source checkout import path enter the child.
                env={"PATH": os.defpath, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        )
        observe_owned(
            "catalog-cli-process-created",
            pid=child.process.pid,
            process_group=child.process.pid,
            executable=str(interpreter),
            directory=str(directory),
        )
        try:
            yield child
        finally:
            forced = False
            try:
                if child.process.returncode is None:
                    child.send_signal(signal.SIGTERM)
                try:
                    stdout, stderr = await child.wait()
                except TimeoutError:
                    forced = True
                    child.process.kill()
                    stdout, stderr = await child.wait(timeout=5)
            finally:
                if child.process.returncode is None:
                    forced = True
                    child.process.kill()
                    await asyncio.wait_for(child.process.wait(), 5)
                await asyncio.wait_for(
                    asyncio.gather(child.stdout, child.stderr, return_exceptions=True), 5
                )
                observe_owned(
                    "catalog-cli-process-reaped",
                    pid=child.process.pid,
                    returncode=child.process.returncode,
                    forced=forced,
                )
            if forced:
                raise AssertionError("Catalog command required forced cleanup")
            # Fixed diagnostics are permitted for refusal; arbitrary output,
            # protected values and paths are never copied to assertion output.
            protected_values = (
                key.encode(),
                Path(custody.token_file).read_bytes().strip(),
                b"BEGIN PRIVATE KEY",
                str(directory).encode(),
                original["control_origin"].encode(),
                custody.api_origin.encode(),
            )
            if stdout or stderr not in (b"", b"Catalog gateway unavailable.\n"):
                raise AssertionError("Catalog command emitted noncanonical diagnostics")
            if any(value and value in stderr for value in protected_values):
                raise AssertionError("Catalog command exposed protected fixture input")
            if child.process.returncode == 0 and stderr:
                raise AssertionError("Successful catalog command emitted a failure diagnostic")
            if any(path.read_bytes() != raw for path, raw in captured.items()):
                raise AssertionError("Catalog command changed its frozen startup documents")
            with pytest.raises(ProcessLookupError):
                os.killpg(child.process.pid, 0)


def test_command_picks_up_after_start_and_retains_exact_durable_result(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key, admit=False) as trial:
                before = trial.client.get(trial.path).json()
                async with running_command(trial, key) as child:
                    await eventually(lambda: "discover" in trial.control_observations, child)
                    assert not calls and states(trial) == {} and journal(trial) == []
                    admitted = check(trial)
                    assert admitted.status_code == 202
                    operation = admitted.json()["operation_id"]
                    await eventually(
                        lambda: states(trial).get(operation) == (trial.project, "succeeded", True),
                        child,
                    )
                    result = trial.client.get(admitted.headers["location"]).json()
                    assert result["catalog_observation"]["model_ids"] == ["provider/model"]
                    assert result["catalog_observation"]["credential_promotion"] == "not_performed"
                    discoveries = trial.control_observations.count("discover")
                    await eventually(
                        lambda: trial.control_observations.count("discover") >= discoveries + 2,
                        child,
                    )
                    child.send_signal(signal.SIGTERM)
                    await child.wait()
                    assert child.process.returncode == 0
                assert calls == [("GET", "/v1/models", True)]
                assert journal(trial) == [("succeeded", True, True, result["catalog_observation"])]
                assert trial.client.get(trial.path).json() == before

    asyncio.run(run())


def test_idle_sigterm_exits_without_admitting_work(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key, admit=False) as trial:
                async with running_command(trial, key) as child:
                    await eventually(lambda: "discover" in trial.control_observations, child)
                    child.send_signal(signal.SIGTERM)
                    await child.wait(timeout=5)
                    assert child.process.returncode == 0
                assert not calls and states(trial) == {} and journal(trial) == []

    asyncio.run(run())


@pytest.mark.parametrize("boundary", ["custody", "provider"])
def test_sigint_joins_real_inflight_work_and_stops_new_intake(protocol, tmp_path, boundary):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(
            tmp_path, key, response(catalog("provider/model")), pause=boundary == "provider"
        ) as (policy, calls, provider_received):
            with native_trial(protocol, tmp_path, policy, key, max_pending_checks=2) as trial:
                later_candidate = staged_candidate(trial, key)
                received, release = threading.Event(), threading.Event()
                original = trial.custody._model_response

                def held_custody(request):
                    if request.command == "GET":
                        received.set()
                        if not release.wait(5):
                            raise AssertionError("Fixture custody release did not arrive")
                    return original(request)

                if boundary == "custody":
                    trial.custody._model_response = held_custody
                async with running_command(trial, key) as child:
                    try:
                        await eventually(
                            received.is_set if boundary == "custody" else provider_received.is_set,
                            child,
                        )
                        child.send_signal(signal.SIGINT)
                        await asyncio.sleep(0.1)
                        assert child.process.returncode is None
                        child.send_signal(signal.SIGINT)
                        await asyncio.sleep(0.1)
                        assert child.process.returncode is None
                        later = check(later_candidate)
                        assert later.status_code == 202
                    finally:
                        release.set()
                    await child.wait(timeout=8)
                    assert child.process.returncode == 0
                result = trial.client.get(trial.response.headers["location"]).json()
                expected = "succeeded" if boundary == "custody" else "reconciliation_required"
                assert result["state"] == expected
                assert calls == [("GET", "/v1/models", True)] and len(journal(trial)) == 1
                assert states(trial)[later.json()["operation_id"]] == (
                    trial.project,
                    "accepted",
                    False,
                )

    asyncio.run(run())


def test_lost_dispatch_reply_retains_claim_without_provider_send_or_retry(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key, lose_dispatch_reply=True) as trial:
                async with running_command(trial, key) as child:
                    await eventually(
                        lambda: journal(trial) == [("dispatched", False, True, None)], child
                    )
                    discoveries = trial.control_observations.count("discover")
                    await eventually(
                        lambda: trial.control_observations.count("discover") >= discoveries + 2,
                        child,
                    )
                    assert trial.control_observations.count("claim") == 1
                    assert trial.control_observations.count("dispatch") == 1
                    child.send_signal(signal.SIGTERM)
                    await child.wait()
                    assert child.process.returncode == 0
                assert journal(trial) == [("dispatched", False, True, None)]
                assert not calls and check(trial).status_code == 409

    asyncio.run(run())


@pytest.mark.parametrize("invalid", ["approval", "profile", "boot-cas"])
def test_wrong_original_input_refuses_before_provider_effect(protocol, tmp_path, invalid):
    key = secrets.token_urlsafe(32)

    def change(documents, settings):
        if invalid == "approval":
            documents["catalog"]["deployment_profile_sha256"] = "f" * 64
        elif invalid == "profile":
            documents["deployment"]["spec"]["services"][-1]["endpoint"] = (
                "https://other.example.invalid/v1"
            )
        else:
            settings["expected_boot_epoch"] = 1

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key) as trial:
                before = states(trial)
                async with running_command(trial, key, change=change) as child:
                    await child.wait(timeout=8)
                    assert child.process.returncode != 0
                assert not calls and journal(trial) == [] and states(trial) == before

    asyncio.run(run())


def test_independent_control_approval_mismatch_does_not_adopt_pending_work(protocol, tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            with native_trial(protocol, tmp_path, policy, key, control_max_models=99) as trial:
                assert trial.catalog_document["approvals"][0]["max_models"] == 100
                assert trial.control_catalog_document["approvals"][0]["max_models"] == 99
                before = states(trial)
                async with running_command(trial, key) as child:
                    await eventually(
                        lambda: trial.control_observations.count("discover") >= 3, child
                    )
                    child.send_signal(signal.SIGTERM)
                    await child.wait()
                    assert child.process.returncode == 0
                assert not calls and journal(trial) == [] and states(trial) == before

    asyncio.run(run())
