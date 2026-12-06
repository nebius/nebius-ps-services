"""Real pinned local MinIO and native SDK; no cloud/provider qualification.

Administrative fixture setup is separate from product custody calls. Credentials
are generated into protected runtime files, never command arguments or logs.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError
from tests.integration.test_workspace_custody_wire import deadline, destination

from ai_support.cloud_workspaces.custody import ObjectStoreBinding, S3Custody
from ai_support.cloud_workspaces.upload_types import WriteIntent
from ai_support.upload_spool import VerifiedSpool

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def objects(tmp_path_factory, record_testsuite_property):
    spec = importlib.util.spec_from_file_location(
        "custody_image", Path(__file__).parents[1] / "fixtures/domain_image/prepare.py"
    )
    image = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(image)
    image_id = image.require_image()  # Existing prepared image only; no build/pull.
    folder = tmp_path_factory.mktemp("custody-object-fixture")
    folder.chmod(0o700)
    owner = "custody-" + secrets.token_hex(16)
    (folder / "owner.json").write_text(
        json.dumps({"owner": owner, "image_id": image_id, "cleaned": False})
    )
    record_testsuite_property("custody_fixture_owner", owner)
    record_testsuite_property("custody_fixture_image", image_id)
    access, secret = secrets.token_hex(16), secrets.token_hex(32)
    env_file = folder / "server.env"
    env_file.write_text(
        f"MINIO_ROOT_USER={access}\nMINIO_ROOT_PASSWORD={secret}\nMINIO_BROWSER=off\n"
    )
    env_file.chmod(0o600)
    client = None
    try:
        image.docker(
            "run",
            "--detach",
            "--pull=never",
            "--name",
            owner,
            "--label",
            "aep.custody.owner=" + owner,
            "--user",
            "65532:65532",
            "--memory",
            "512m",
            "--memory-swap",
            "512m",
            "--cpus",
            "0.5",
            "--pids-limit",
            "64",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--tmpfs",
            "/data:rw,nosuid,nodev,size=256m,uid=65532,gid=65532",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=16m,uid=65532,gid=65532",
            "--env-file",
            str(env_file),
            "--publish",
            "127.0.0.1::9000",
            image_id,
            "minio",
            "server",
            "/data",
            "--address",
            ":9000",
        )
        ports = json.loads(
            image.docker(
                "inspect", "--format", '{{json (index .NetworkSettings.Ports "9000/tcp")}}', owner
            ).stdout
        )
        assert len(ports) == 1 and ports[0]["HostIp"] == "127.0.0.1"
        endpoint = "http://127.0.0.1:" + ports[0]["HostPort"]
        client = boto3.session.Session().client(
            "s3",
            endpoint_url=endpoint,
            region_name="us-east-1",
            aws_access_key_id=access,
            aws_secret_access_key=secret,
            config=Config(
                proxies={}, retries={"total_max_attempts": 1}, connect_timeout=1, read_timeout=2
            ),
        )
        ready = time.monotonic() + 30
        while True:
            try:
                client.list_buckets()
                break
            except Exception:
                if time.monotonic() >= ready:
                    raise AssertionError("Owned object fixture did not become ready") from None
                time.sleep(0.1)
        client.create_bucket(Bucket="custody-fixture")
        client.put_bucket_versioning(
            Bucket="custody-fixture", VersioningConfiguration={"Status": "Enabled"}
        )
        assert client.get_bucket_versioning(Bucket="custody-fixture")["Status"] == "Enabled"
        binding = ObjectStoreBinding(
            storage_binding_id="local-objects",
            endpoint_url=endpoint,
            region="us-east-1",
            bucket="custody-fixture",
            namespace="workspace",
            access_key_id=access,
            secret_access_key=secret,
        )
        yield binding, client, image_id
    finally:
        if client is not None:
            client.close()
        found = image.docker(
            "ps",
            "-aq",
            "--filter",
            "name=^/" + owner + "$",
            "--filter",
            "label=aep.custody.owner=" + owner,
        ).stdout.splitlines()
        if found:
            assert len(found) == 1
            image.docker("stop", "--time", "5", owner)
            image.docker("rm", "--volumes", owner)
        assert not image.docker("ps", "-aq", "--filter", "name=^/" + owner + "$").stdout.strip()
        env_file.unlink()
        (folder / "owner.json").write_text(
            json.dumps({"owner": owner, "image_id": image_id, "cleaned": True})
        )
        record_testsuite_property(
            "custody_fixture_cleanup", "exact_container_absent_and_env_removed"
        )


def source_file(tmp_path, payload):
    path = tmp_path / secrets.token_hex(8)
    path.write_bytes(payload)
    path.chmod(0o600)
    fd = os.open(path, os.O_RDONLY)
    return VerifiedSpool(fd=fd, bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())


def intent_for(binding, spool):
    return WriteIntent(
        storage_binding_id=binding.storage_binding_id,
        object_id=secrets.token_hex(16),
        operation_id=secrets.token_hex(16),
        intent_digest=secrets.token_hex(32),
        expected_sha256=spool.sha256,
        expected_bytes=spool.bytes,
        media_type="text/markdown",
    )


def test_real_conditional_create_versions_integrity_and_exact_cleanup(objects, tmp_path):
    binding, observer, image_id = objects
    adapter = S3Custody(binding)
    spool = source_file(tmp_path, b"# First immutable upload\n")
    intent = intent_for(binding, spool)
    try:
        # Two independent callers challenge the provider's conditional-create
        # semantics. This is not an application retry or duplicate dispatch.
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(lambda _: adapter.put_once(intent, spool, deadline()), range(2))
            )
        assert sorted(r.state for r in results) == ["candidate", "unknown"]
        assert all(r.local_quiescent for r in results)
        key = binding.namespace + "/objects/" + intent.object_id
        versions = observer.list_object_versions(Bucket=binding.bucket, Prefix=key)
        assert len(versions["Versions"]) == 1
        version_id = versions["Versions"][0]["VersionId"]
        assert version_id and version_id != "null"
        original = observer.get_object(Bucket=binding.bucket, Key=key, VersionId=version_id)
        try:
            assert original["Body"].read() == b"# First immutable upload\n"
        finally:
            original["Body"].close()
        with destination(tmp_path) as fd:
            recovered = adapter.recover(intent, fd, deadline())
            assert recovered.state == "verified" and recovered.local_quiescent
            assert os.pread(fd, spool.bytes, 0) == b"# First immutable upload\n"
        assert recovered.custody.version.provider_version_id == version_id
        # A later fixture-admin version makes discovery ambiguous. Explicit
        # immutable reads still select the original bytes, never latest.
        replacement = observer.put_object(Bucket=binding.bucket, Key=key, Body=b"foreign version")
        with destination(tmp_path) as fd:
            assert adapter.recover(intent, fd, deadline()).state == "ambiguous"
        with destination(tmp_path) as fd:
            exact = adapter.read_verified(recovered.custody, fd, deadline())
            assert (
                exact.state == "verified"
                and os.pread(fd, spool.bytes, 0) == b"# First immutable upload\n"
            )
        assert adapter.delete_exact(recovered.custody.version, deadline()).state == "absent"
        with pytest.raises(ClientError) as gone:
            observer.get_object(Bucket=binding.bucket, Key=key, VersionId=version_id)
        assert gone.value.response["ResponseMetadata"]["HTTPStatusCode"] == 404
        remaining = observer.get_object(
            Bucket=binding.bucket, Key=key, VersionId=replacement["VersionId"]
        )
        try:
            assert remaining["Body"].read() == b"foreign version"
        finally:
            remaining["Body"].close()
        assert image_id.startswith("sha256:") and adapter.close()
    finally:
        os.close(spool.fd)


def test_real_wrong_credentials_cannot_claim_custody(objects, tmp_path):
    binding, _, _ = objects
    spool = source_file(tmp_path, b"private bytes")
    intent = intent_for(binding, spool)
    try:
        wrong = S3Custody(replace(binding, secret_access_key=secrets.token_hex(32)))
        result = wrong.put_once(intent, spool, deadline())
        assert result.state == "unknown" and result.version is None and result.local_quiescent
        with destination(tmp_path) as fd:
            result = wrong.recover(intent, fd, deadline())
            assert result.state == "unknown" and result.custody is None
        assert wrong.close()
    finally:
        os.close(spool.fd)


def test_real_hundred_mib_is_streamed_and_verified(objects, tmp_path):
    binding, observer, _ = objects
    path = tmp_path / "large-source"
    digest = hashlib.sha256()
    chunk = b"x" * (1024 * 1024)
    with path.open("xb") as writer:
        os.chmod(path, 0o600)
        for _ in range(100):
            writer.write(chunk)
            digest.update(chunk)
    fd = os.open(path, os.O_RDONLY)
    spool = VerifiedSpool(fd=fd, bytes=100 * 1024 * 1024, sha256=digest.hexdigest())
    intent = intent_for(binding, spool)
    adapter = S3Custody(binding)
    try:
        put_result = adapter.put_once(intent, spool, deadline(120))
        assert put_result.state == "candidate" and put_result.local_quiescent
    finally:
        os.close(fd)
        path.unlink()
    with destination(tmp_path) as output:
        result = adapter.recover(intent, output, deadline(120))
        assert result.state == "verified" and result.local_quiescent
        assert os.fstat(output).st_size == spool.bytes
        assert result.custody.sha256 == digest.hexdigest()
    independent = observer.get_object(
        Bucket=binding.bucket,
        Key=binding.namespace + "/objects/" + intent.object_id,
        VersionId=result.custody.version.provider_version_id,
    )
    observed = hashlib.sha256()
    try:
        for data in independent["Body"].iter_chunks(64 * 1024):
            observed.update(data)
    finally:
        independent["Body"].close()
    assert observed.hexdigest() == digest.hexdigest()
    assert adapter.delete_exact(result.custody.version, deadline()).state == "absent"
    assert adapter.close()
