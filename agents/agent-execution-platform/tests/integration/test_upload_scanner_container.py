"""Explicit local qualification of the exact product command, with no mounts/network.

The caller supplies a private JSON ScannerBinding file and a previously built,
source-bound image. Tests never pull/build images or discover an ambient context.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest

from ai_support.cloud_workspaces.scanner import LocalScanner, ScannerBinding
from ai_support.cloud_workspaces.upload_types import (
    MAX_UPLOAD_BYTES,
    PROFILE_DIGEST,
    ScanIntent,
)
from ai_support.upload_spool import VerifiedSpool

pytestmark = [pytest.mark.external, pytest.mark.integration]


@pytest.fixture
def external_target():
    path = os.environ.get("AEP_SCANNER_TEST_BINDING")
    if not path:
        pytest.skip("explicit private local scanner binding required")
    value = json.loads(Path(path).read_text())
    scanner = LocalScanner(ScannerBinding.from_mapping(value))
    try:
        assert scanner.binding.binding_id == "local-scanner-qualification"
        scanner._engine(time.monotonic() + 10)
        image = scanner._json(
            ["image", "inspect", scanner.binding.image_digest], time.monotonic() + 10
        )
        from ai_support.cloud_workspaces import scan_worker, upload_types

        sources = {
            Path(module.__file__).name: hashlib.sha256(
                Path(module.__file__).read_bytes()
            ).hexdigest()
            for module in (scan_worker, upload_types)
        }
        expected = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()
        assert image[0]["Config"]["Labels"]["org.aep.scanner-source-sha256"] == expected
        assert image[0]["Id"] == scanner.binding.image_digest
        assert image[0]["Os"] == "linux" and image[0]["Architecture"] == "arm64"
        return scanner.binding.engine_identity
    finally:
        scanner.close()


@pytest.fixture
def adapter(external_network):
    value = json.loads(Path(os.environ["AEP_SCANNER_TEST_BINDING"]).read_text())
    scanner = LocalScanner(ScannerBinding.from_mapping(value))
    yield scanner
    scanner.close()


def execute(
    adapter, tmp_path, chunks, *, media="text/plain", expected="accepted", concurrent_cleanup=False
):
    path = tmp_path / "original"
    digest = hashlib.sha256()
    size = 0
    with path.open("wb") as stream:
        for chunk in chunks:
            size += len(chunk)
            digest.update(chunk)
            stream.write(chunk)
    path.chmod(0o400)
    value = ScanIntent(
        scan_id=uuid.uuid4().hex,
        engine_binding_id=adapter.binding.binding_id,
        custody_identity="qualification-original",
        input_binding_digest=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
        expected_sha256=digest.hexdigest(),
        expected_bytes=size,
        media_type=media,
        policy_digest=PROFILE_DIGEST,
        scanner_profile_digest=PROFILE_DIGEST,
        image_digest=adapter.binding.image_digest,
        deadline=datetime.now(UTC) + timedelta(seconds=60),
    )
    fd = os.open(path, os.O_RDONLY)
    try:
        os.lseek(fd, 1, os.SEEK_SET)
        started = adapter.start(value, VerifiedSpool(fd=fd, sha256=digest.hexdigest(), bytes=size))
        assert os.lseek(fd, 0, os.SEEK_CUR) == 1
    finally:
        os.close(fd)
    # Failure leaves a diagnostic identity without silently removing unknown work.
    observation = adapter.observe(value, started.handle)
    record = {"start": asdict(started), "observation": asdict(observation)}
    (tmp_path / "observations.json").write_text(json.dumps(record, indent=2))
    assert started.dispatched is True
    assert started.local_quiescent
    assert started.handle is not None
    inspection = adapter._inspect(value, started.handle.runtime_identity, time.monotonic() + 10)
    (tmp_path / "container-controls.json").write_text(json.dumps(inspection, indent=2))
    assert observation.phase == "exited" and observation.quiescent
    assert observation.verdict == expected
    assert observation.actual_sha256 == digest.hexdigest() and observation.actual_bytes == size
    fresh = LocalScanner(adapter.binding)
    try:
        rediscovered = fresh.observe(value)
        assert rediscovered.phase == "exited" and not rediscovered.quiescent
        assert rediscovered.verdict is None
        assert not fresh.cleanup(value, None, rediscovered).cleaned
    finally:
        fresh.close()
    # Represents the API's required durable-observation boundary. The adapter has
    # no DB access; its cleanup consumes only this exact terminal observation.
    persisted = json.loads((tmp_path / "observations.json").read_text())
    assert persisted["observation"] == asdict(observation)
    if concurrent_cleanup:
        original = adapter._run
        barrier = Barrier(2)

        def together(args, deadline, **kwargs):
            if args[:2] == ["container", "rm"]:
                barrier.wait(timeout=3)
            return original(args, deadline, **kwargs)

        adapter._run = together
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                first = workers.submit(adapter.cleanup, value, started.handle, observation)
                second = workers.submit(adapter.cleanup, value, started.handle, observation)
                cleanup, repeated = first.result(timeout=10), second.result(timeout=10)
        finally:
            adapter._run = original
    else:
        cleanup = adapter.cleanup(value, started.handle, observation)
        repeated = adapter.cleanup(value, started.handle, observation)
    assert cleanup.cleaned and cleanup.quiescent
    assert repeated is cleanup
    assert adapter.observe(value).phase == "absent"
    record["cleanup"] = asdict(cleanup)
    (tmp_path / "observations.json").write_text(json.dumps(record, indent=2))
    adapter.retire(value, cleanup)
    adapter.retire(value, repeated)
    assert not adapter._attempts
    return value, started


@pytest.mark.parametrize("media", ["text/plain", "text/markdown"])
def test_product_container_valid_utf8(adapter, tmp_path, media):
    execute(adapter, tmp_path, ["plain λ\ttext\r\n<script>inert</script>".encode()], media=media)


@pytest.mark.parametrize("data", [b"bad\xffutf8", b"nul\x00control", b"incomplete\xe2"])
def test_product_container_rejects_invalid_format(adapter, tmp_path, data):
    execute(adapter, tmp_path, [data], expected="blocked")


def test_product_container_100mib_with_128mib_limit(adapter, tmp_path):
    execute(adapter, tmp_path, (b"a" * 65536 for _ in range(MAX_UPLOAD_BYTES // 65536)))


def test_native_concurrent_cleanup_keeps_stable_retirement_receipt(adapter, tmp_path):
    execute(adapter, tmp_path, [b"same attempt, two completion callers\n"], concurrent_cleanup=True)


def test_binding_mismatch_is_definite_no_send(adapter, tmp_path):
    value = ScanIntent(
        scan_id=uuid.uuid4().hex,
        engine_binding_id=adapter.binding.binding_id,
        custody_identity="fixture",
        input_binding_digest="0" * 64,
        expected_sha256="0" * 64,
        expected_bytes=1,
        media_type="text/plain",
        policy_digest=PROFILE_DIGEST,
        scanner_profile_digest=PROFILE_DIGEST,
        image_digest=adapter.binding.image_digest,
        deadline=datetime.now(UTC) + timedelta(seconds=60),
    )
    wrong = replace(value, engine_binding_id="other")
    result = adapter.start(wrong, VerifiedSpool(fd=-1, sha256="0" * 64, bytes=1))
    assert result.dispatched is False and result.handle is None
    assert adapter.observe(value).phase == "absent"


@pytest.mark.parametrize("operation", ["create", "start"])
def test_native_lost_response_retains_unknown_without_resubmit(
    adapter, tmp_path, monkeypatch, operation
):
    """Declared fault trial; final exact fixture removal is not product cleanup proof."""
    data = b"unknown response\n"
    path = tmp_path / "original"
    path.write_bytes(data)
    value = ScanIntent(
        scan_id=uuid.uuid4().hex,
        engine_binding_id=adapter.binding.binding_id,
        custody_identity="qualification-unknown",
        input_binding_digest="d" * 64,
        expected_sha256=hashlib.sha256(data).hexdigest(),
        expected_bytes=len(data),
        media_type="text/plain",
        policy_digest=PROFILE_DIGEST,
        scanner_profile_digest=PROFILE_DIGEST,
        image_digest=adapter.binding.image_digest,
        deadline=datetime.now(UTC) + timedelta(seconds=60),
    )
    original = adapter._run
    calls = []

    def lose(args, deadline, **kwargs):
        calls.append(args[:2])
        result = original(args, deadline, **kwargs)
        if args[:2] == ["container", operation]:
            raise TimeoutError("declared response loss after real completed CLI")
        return result

    monkeypatch.setattr(adapter, "_run", lose)
    fd = os.open(path, os.O_RDONLY)
    runtime = None
    try:
        spool = VerifiedSpool(fd=fd, sha256=value.expected_sha256, bytes=len(data))
        started = adapter.start(value, spool)
        assert started.dispatched is None and started.local_quiescent
        observation = adapter.observe(value)
        runtime = observation.runtime_identity
        assert runtime is not None
        assert observation.phase == ("created" if operation == "create" else "exited")
        assert not observation.quiescent and observation.verdict is None
        assert not adapter.cleanup(value, started.handle, observation).cleaned
        assert adapter.start(value, spool).dispatched is None
        assert calls.count(["container", "create"]) == 1
        assert calls.count(["container", "start"]) == (operation == "start")
        (tmp_path / "retained-unknown.json").write_text(json.dumps(asdict(observation), indent=2))
    finally:
        os.close(fd)
        # The fixture knows its injected failure followed completed sender return.
        # Recovery does not turn the product's unresolved observation into success.
        monkeypatch.setattr(adapter, "_run", original)
        if runtime is not None:
            inspected = adapter._inspect(value, runtime, time.monotonic() + 10)
            assert inspected["State"]["Running"] is False
            code, _ = original(["container", "rm", runtime], time.monotonic() + 10)
            assert code == 0
            assert adapter._discover(value, time.monotonic() + 10) is None
            (tmp_path / "fixture-cleanup.json").write_text(
                json.dumps(
                    {
                        "runtime_identity": runtime,
                        "scope": "post-criterion fixture recovery",
                        "absent": True,
                    }
                )
            )
