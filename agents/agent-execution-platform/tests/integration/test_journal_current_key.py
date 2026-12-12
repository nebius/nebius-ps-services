"""Actual SDK/MinIO response observations; no provider or allocation qualification.

The ordinary installed candidate must be available to the isolated SDK child.
Fixture administration and independent history reads never supply product results.
"""

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.fixtures.installation_witness import WitnessPeer, observe_processes
from tests.integration.test_workspace_custody_s3 import objects as _objects
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support import s3_io
from ai_support.local_operators import journal_storage
from ai_support.local_operators.journal_storage import JournalStorage

objects = _objects
pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module", autouse=True)
def exact_installed_candidate():
    """Read-only import preflight, before any disposable service is launched."""
    modules = (journal_storage, s3_io)
    expected = {
        module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
        for module in modules
    }
    script = (
        "import hashlib,importlib,json;from pathlib import Path;"
        "names=('ai_support.local_operators.journal_storage','ai_support.s3_io');"
        "print(json.dumps({name:hashlib.sha256(Path(importlib.import_module(name).__file__).read_bytes()).hexdigest() for name in names}))"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=5,
        cwd=os.path.abspath(os.sep),
        env={"PATH": os.defpath, "AWS_EC2_METADATA_DISABLED": "true"},
        check=False,
    )
    assert result.returncode == 0, "Isolated SDK child requires an ordinary installed candidate"
    assert len(result.stdout) <= 1024 and json.loads(result.stdout) == expected, (
        "Isolated SDK child source differs from the tested candidate"
    )


def expiry(seconds=30):
    return datetime.now(UTC) + timedelta(seconds=seconds)


@contextmanager
def peer_owner(objects, tmp_path, monkeypatch):
    with observe_processes(monkeypatch):
        peer = WitnessPeer(objects, tmp_path)
        owner = None
        try:
            owner = JournalStorage(peer.binding, peer.ca, hashlib.sha256(peer.ca).hexdigest())
            yield peer, owner
        finally:
            try:
                peer.release.set()
                if owner is not None:
                    assert owner.close()
            finally:
                peer.close()


def history(objects, key):
    binding, observer, _ = objects
    result = observer.list_object_versions(Bucket=binding.bucket, Prefix=key)
    assert not result.get("IsTruncated")
    return tuple(
        sorted(
            (kind, row["Key"], row["VersionId"], row.get("ETag"))
            for kind in ("Versions", "DeleteMarkers")
            for row in result.get(kind, [])
            if row["Key"] == key
        )
    )


def two_reads(events, key):
    assert len(events) == 2
    first, second = (event[0] for event in events)
    assert first.method == second.method == "GET"
    assert first.query == (("versioning", ("",)),)
    assert second.key == key and second.query == () and second.version_id is None


def unknown(result, reason="unknown"):
    assert (result.state, result.reason, result.local_quiescent) == ("unknown", reason, True)
    assert result.raw is result.version_id is result.etag is None


def test_real_empty_current_and_product_put_preserve_exact_history(objects, tmp_path, monkeypatch):
    with peer_owner(objects, tmp_path, monkeypatch) as (peer, owner):
        key = peer.binding.namespace + "/current"
        assert history(objects, key) == ()
        result = owner.current_key(key, expiry(), cancel_event=threading.Event())
        assert (result.state, result.reason, result.local_quiescent) == (
            "no_such_key_response",
            "no_such_key",
            True,
        )
        assert result.raw is result.version_id is result.etag is None
        two_reads(peer.events, key)
        assert history(objects, key) == ()
        raw = b'{"phase":"current-observation","original":"bytes"}\n'
        created = owner.put(key, raw, expiry(), create=True)
        assert created.state == "verified" and created.local_quiescent
        before = history(objects, key)
        assert len(before) == 1
        start = len(peer.events)
        result = owner.current_key(key, expiry(), cancel_event=threading.Event())
        assert (result.state, result.reason, result.local_quiescent) == (
            "object_response",
            "object",
            True,
        )
        assert (result.raw, result.version_id, result.etag) == (
            raw,
            created.version_id,
            created.etag,
        )
        two_reads(peer.events[start:], key)
        binding, observer, _ = objects
        exact = observer.get_object(Bucket=binding.bucket, Key=key, VersionId=result.version_id)
        try:
            assert exact["Body"].read(16385) == raw and exact["Body"].read(1) == b""
            assert exact["VersionId"] == result.version_id and exact["ETag"] == result.etag
        finally:
            exact["Body"].close()
        assert history(objects, key) == before


@pytest.mark.parametrize("fault", ["credentials", "ca", "hostname", "missing_bucket"])
def test_actual_authentication_and_bucket_failures_are_unknown(
    objects, tmp_path, monkeypatch, fault
):
    with peer_owner(objects, tmp_path, monkeypatch) as (peer, _owner):
        binding, ca = peer.binding, peer.ca
        if fault == "credentials":
            binding = replace(binding, secret_access_key="deliberately-invalid-fixture-secret")
        elif fault == "ca":
            ca, _ = certificate_material()
        elif fault == "hostname":
            binding = replace(
                binding, endpoint_url=binding.endpoint_url.replace("127.0.0.1", "localhost")
            )
        else:
            binding = replace(binding, bucket="missing-current-key-fixture")
        owner = JournalStorage(binding, ca, hashlib.sha256(ca).hexdigest())
        key = binding.namespace + "/current"
        before = history(objects, key)
        try:
            unknown(owner.current_key(key, expiry(), cancel_event=threading.Event()))
            assert len(peer.events) == (0 if fault in {"ca", "hostname"} else 1)
            assert history(objects, key) == before
        finally:
            assert owner.close()


def test_actual_suspended_versioning_stops_before_current_read(objects, tmp_path, monkeypatch):
    with peer_owner(objects, tmp_path, monkeypatch) as (peer, owner):
        binding, observer, _ = objects
        key = peer.binding.namespace + "/current"
        before = history(objects, key)
        observer.put_bucket_versioning(
            Bucket=binding.bucket, VersioningConfiguration={"Status": "Suspended"}
        )
        try:
            unknown(owner.current_key(key, expiry(), cancel_event=threading.Event()))
            assert len(peer.events) == 1 and peer.events[0][0].query == (("versioning", ("",)),)
            assert history(objects, key) == before
        finally:
            observer.put_bucket_versioning(
                Bucket=binding.bucket, VersioningConfiguration={"Status": "Enabled"}
            )
            assert observer.get_bucket_versioning(Bucket=binding.bucket)["Status"] == "Enabled"


def test_actual_current_delete_marker_is_not_no_such_key(objects, tmp_path, monkeypatch):
    with peer_owner(objects, tmp_path, monkeypatch) as (peer, owner):
        binding, observer, _ = objects
        key = peer.binding.namespace + "/current"
        created = owner.put(key, b'{"phase":"before-deletion"}', expiry(), create=True)
        assert created.state == "verified"
        deleted = observer.delete_object(Bucket=binding.bucket, Key=key)  # Declared fixture fault.
        assert deleted["DeleteMarker"] is True
        before, start = history(objects, key), len(peer.events)
        assert len(before) == 2 and any(row[0] == "DeleteMarkers" for row in before)
        unknown(owner.current_key(key, expiry(), cancel_event=threading.Event()))
        two_reads(peer.events[start:], key)
        assert history(objects, key) == before


def test_lost_actual_current_reply_is_unknown_without_retry(objects, tmp_path, monkeypatch):
    with peer_owner(objects, tmp_path, monkeypatch) as (peer, owner):
        key = peer.binding.namespace + "/current"
        before = history(objects, key)
        peer.after_response = lambda request, reply: False if request.key == key else None
        unknown(owner.current_key(key, expiry(), cancel_event=threading.Event()))
        two_reads(peer.events, key)
        assert peer.events[1][1] == 404
        assert history(objects, key) == before


@pytest.mark.parametrize("cancelled", [False, True])
def test_deadline_and_cancellation_with_held_actual_reply_reap_child(
    objects, tmp_path, monkeypatch, cancelled
):
    with peer_owner(objects, tmp_path, monkeypatch) as (peer, owner):
        key = peer.binding.namespace + "/current"
        before = history(objects, key)
        seen, cancel = threading.Event(), threading.Event()

        def hold(request, reply):
            if request.key == key:
                seen.set()
                peer.release.wait(5)
            return None

        peer.after_response = hold
        helper = None
        if cancelled:

            def cancel_after_reply():
                if seen.wait(5):
                    cancel.set()

            helper = threading.Thread(target=cancel_after_reply)
            helper.start()
        started = time.monotonic()
        try:
            result = owner.current_key(key, expiry(5 if cancelled else 2), cancel_event=cancel)
            assert seen.is_set()
            unknown(result, "cancelled" if cancelled else "deadline")
            assert time.monotonic() - started < 4
            assert not owner._children._unreaped
            two_reads(peer.events, key)
            assert history(objects, key) == before
        finally:
            peer.release.set()
            if helper:
                helper.join(6)
                assert not helper.is_alive()


def test_precancelled_current_key_performs_no_send(objects, tmp_path, monkeypatch):
    with peer_owner(objects, tmp_path, monkeypatch) as (peer, owner):
        cancel = threading.Event()
        cancel.set()
        key = peer.binding.namespace + "/current"
        before = history(objects, key)
        unknown(owner.current_key(key, expiry(), cancel_event=cancel), "cancelled")
        assert not peer.events and history(objects, key) == before
