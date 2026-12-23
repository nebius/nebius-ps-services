from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace

import pytest

from ai_support.cloud_workspaces.custody import (
    CustodyError,
    ObjectStoreBinding,
    S3Custody,
    _bound_metadata,
)
from ai_support.cloud_workspaces.upload_types import (
    MAX_UPLOAD_BYTES,
    PROFILE,
    PROFILE_DIGEST,
    WriteIntent,
)
from ai_support.contracts import canonical_json
from ai_support.upload_spool import VerifiedSpool


def binding():
    # Deliberately nonfunctional unit-only values, never operational credentials.
    return ObjectStoreBinding(
        storage_binding_id="unit",
        endpoint_url="https://example.invalid",
        region="unit-region",
        bucket="unit-bucket",
        namespace="unit",
        access_key_id="unit",
        secret_access_key="unit",
    )


def test_closed_profile_is_canonical_and_immutable():
    assert sha256(canonical_json(dict(PROFILE))).hexdigest() == PROFILE_DIGEST
    with pytest.raises(TypeError):
        PROFILE["max_upload_bytes"] = 1
    value = binding()
    with pytest.raises(FrozenInstanceError):
        value.bucket = "other"
    assert "unit" not in repr(value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("endpoint_url", "http://example.invalid"),
        ("endpoint_url", "https://a.invalid/path"),
        ("endpoint_url", "https://user:pass@a.invalid"),
        ("endpoint_url", "https://a.invalid?x=1"),
        ("endpoint_url", "https://a.invalid#x"),
        ("endpoint_url", "https://a.invalid:99999"),
        ("namespace", "../other"),
        ("namespace", "a//b"),
        ("namespace", "/root"),
        ("bucket", "arn:aws:s3:bucket"),
        ("storage_binding_id", ""),
        ("region", None),
        ("access_key_id", ""),
        ("secret_access_key", "bad\nvalue"),
        ("session_token", 1),
    ],
)
def test_binding_refuses_ambient_or_unbounded_configuration(field, value):
    with pytest.raises(CustodyError):
        S3Custody(replace(binding(), **{field: value}))


def test_closed_binding_rejects_unknown_fields():
    with pytest.raises(CustodyError):
        ObjectStoreBinding.from_mapping({"proxy": "http://example.invalid"})


@pytest.mark.parametrize("module", ["boto3", "botocore"])
def test_unqualified_sdk_fails_before_client_or_network(module, monkeypatch):
    import sys

    for name in ("boto3", "botocore"):
        monkeypatch.setitem(
            sys.modules,
            name,
            SimpleNamespace(__version__="1.44.19" if name == module else "1.44.18"),
        )
    with pytest.raises(CustodyError, match="Unqualified custody SDK"):
        S3Custody(binding())


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_bytes", True),
        ("expected_bytes", -1),
        ("expected_bytes", MAX_UPLOAD_BYTES + 1),
        ("expected_sha256", "bad"),
        ("object_id", "../../secret"),
        ("operation_id", ""),
        ("storage_binding_id", "other"),
        ("media_type", "application/pdf"),
    ],
)
def test_invalid_intent_proves_no_send(field, value):
    intent = WriteIntent(
        storage_binding_id="unit",
        object_id="a" * 32,
        operation_id="b" * 32,
        intent_digest="c" * 64,
        expected_sha256=sha256(b"").hexdigest(),
        expected_bytes=0,
        media_type="text/plain",
    )
    result = S3Custody(binding()).put_once(
        replace(intent, **{field: value}),
        VerifiedSpool(fd=-1, sha256="", bytes=0),
        datetime.now(UTC) + timedelta(seconds=1),
    )
    assert result.state == "rejected" and result.dispatched is False and result.local_quiescent


@pytest.mark.parametrize(
    "deadline",
    [
        datetime.now(),
        datetime.now(UTC) - timedelta(seconds=1),
        datetime.now(UTC) + timedelta(hours=1),
    ],
)
def test_invalid_deadline_never_launches_worker(deadline):
    intent = WriteIntent(
        storage_binding_id="unit",
        object_id="a" * 32,
        operation_id="b" * 32,
        intent_digest="c" * 64,
        expected_sha256=sha256(b"").hexdigest(),
        expected_bytes=0,
        media_type="text/plain",
    )
    result = S3Custody(binding()).put_once(
        intent, VerifiedSpool(fd=-1, sha256="", bytes=0), deadline
    )
    assert result.dispatched is False and result.local_quiescent


def test_metadata_guard_bounds_actual_body_read_before_buffering():
    class Body:
        received = 0
        closed = False

        def read(self, size, decode_content):
            assert decode_content is False
            self.received += size
            return b"x" * size

        def close(self):
            self.closed = True

    body = Body()
    response = SimpleNamespace(raw=body, headers={}, status_code=503)
    request = SimpleNamespace(stream_output=False, method="GET")

    def sdk_send(req):
        assert req.stream_output is True
        return response

    session = SimpleNamespace(send=sdk_send)
    _bound_metadata(session)
    with pytest.raises(CustodyError, match="exceeded bound"):
        session.send(request)
    assert body.received == 64 * 1024 + 1 and body.closed
    assert request.stream_output is False
