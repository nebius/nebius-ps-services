"""Direct SDK adapter trials on versioned local storage, without API or child admission."""

import hashlib
import secrets
import time
from contextlib import contextmanager
from dataclasses import replace

import pytest
from tests.integration.test_workspace_custody_s3 import objects as objects
from tests.unit.test_extension_package_validation import FILES, archive, manifest

from ai_support.contracts import canonical_json
from ai_support.extensions.upload_custody import Storage
from ai_support.extensions.upload_store import scope_digest
from ai_support.extensions.upload_types import UploadIntent
from ai_support.upload_spool import Spool

pytestmark = pytest.mark.local_network


@contextmanager
def sealed(data):
    spool = Spool(len(data))
    try:
        spool.write(data)
        yield spool.seal(hashlib.sha256(data).hexdigest(), len(data))
    finally:
        assert spool.cleanup()


@contextmanager
def adapter(binding):
    store = Storage(binding, time.monotonic() + 30)
    try:
        yield store
    finally:
        store.client.close()


@pytest.mark.parametrize("valid", [False, True])
def test_exact_version_inspection_requires_scope_and_intact_archive(objects, valid):
    binding, observer, _ = objects
    identity = secrets.token_hex(16)
    binding = replace(binding, namespace=binding.namespace + "/inspection-" + identity)
    content = archive() if valid else b"inert malformed archive"
    declaration = manifest(content)
    declaration["source"]["reference"] = identity
    for component in declaration["components"]:
        component["artifact_id"] = identity
    raw = canonical_json(declaration)
    intent = UploadIntent(
        artifact_id=identity,
        sha256=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content),
        scope_digest=scope_digest(("tenant", "example"), identity),
    )
    with sealed(content) as body, adapter(binding) as writer:
        written = writer.put(intent, body)
    assert written.sent is True and written.version and not written.verified
    key = binding.namespace + "/extensions/" + identity
    target = {"Bucket": binding.bucket, "Key": key, "VersionId": written.version}
    actual = observer.get_object(**target)
    try:
        assert actual["Body"].read(len(content) + 1) == content
        assert actual["Metadata"]["aep-scope"] == intent.scope_digest
    finally:
        actual["Body"].close()
    foreign = replace(intent, scope_digest=scope_digest(("tenant", "another"), identity))
    with adapter(binding) as reader:
        assert not reader.verify(foreign, written.version).verified
    with adapter(binding) as reader:
        assert reader.verify(intent, written.version).verified
    with sealed(raw) as metadata, adapter(binding) as reader:
        refusal = reader.inspect_package(foreign, written.version, metadata)
        assert refusal.code == "extension_custody_unavailable" and refusal.summary is None
    with sealed(raw) as metadata, adapter(binding) as reader:
        inspected = reader.inspect_package(intent, written.version, metadata)
    if valid:
        assert inspected.summary["carrier_digest"] == intent.sha256
        assert inspected.summary["manifest_digest"] == hashlib.sha256(raw).hexdigest()
        assert inspected.summary["file_count"] == len(FILES)
        assert inspected.summary["qualified_for_runtime"] is False
    else:
        assert inspected.code == "extension_invalid_package" and inspected.summary is None
    listing = observer.list_object_versions(Bucket=binding.bucket, Prefix=key)
    assert not listing["IsTruncated"] and not listing.get("DeleteMarkers")
    assert [row["VersionId"] for row in listing["Versions"]] == [written.version]
