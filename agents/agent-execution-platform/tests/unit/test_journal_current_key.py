"""Malformed protocol boundaries; these doubles never qualify a storage peer."""

import base64
import hashlib
import io
import json
import threading
from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support.local_operators import journal_storage as journal
from ai_support.s3_io import ChildResult, ObjectStoreBinding


def response(raw=b"{}"):
    return {
        "ResponseMetadata": {
            "HTTPStatusCode": 200,
            "HTTPHeaders": {
                "content-length": str(len(raw)),
                "etag": '"opaque"',
                "x-amz-version-id": "version",
            },
        },
        "Body": io.BytesIO(raw),
        "ContentLength": len(raw),
        "VersionId": "version",
        "ETag": '"opaque"',
    }


def missing():
    return {
        "ResponseMetadata": {"HTTPStatusCode": 404, "HTTPHeaders": {}},
        "Error": {"Code": "NoSuchKey", "Key": "journal/key", "Message": "private diagnostic"},
    }


class ParserSDK:
    def __init__(self, reply, versioning=None):
        self.reply = reply
        self.versioning = (
            versioning
            if versioning is not None
            else {"ResponseMetadata": {"HTTPStatusCode": 200}, "Status": "Enabled"}
        )
        self.calls = []

    def call(self, method, **kwargs):
        self.calls.append((method, kwargs))
        if method == "get_bucket_versioning":
            return self.versioning
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.mark.parametrize("raw", [b"x", b"\x00\xffunchanged\r\n", b"x" * 16384])
def test_object_parser_preserves_original_bytes_and_only_two_calls(raw):
    reply = response(raw)
    sdk = ParserSDK(reply)
    result = journal._current_read(sdk, "journal/key")
    assert result == {
        "state": "object_response",
        "reason": "object",
        "raw": base64.b64encode(raw).decode(),
        "version_id": "version",
        "etag": '"opaque"',
    }
    assert sdk.calls == [("get_bucket_versioning", {}), ("get_object", {"Key": "journal/key"})]
    assert reply["Body"].closed


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ContentLength", True),
        ("ContentLength", 2.0),
        ("ContentLength", 0),
        ("ContentLength", -1),
        ("ContentLength", 16385),
        ("ContentLength", 3),
        ("ContentEncoding", "gzip"),
        ("ContentEncoding", False),
        ("VersionId", "null"),
        ("VersionId", ""),
        ("VersionId", "x" * 1025),
        ("VersionId", 3),
        ("ETag", ""),
        ("ETag", "a\nb"),
        ("ETag", "x" * 1025),
        ("ETag", False),
        ("DeleteMarker", False),
        ("DeleteMarker", True),
    ],
)
def test_object_rejects_malformed_fields_and_closes_body(name, value):
    reply = response()
    reply[name] = value
    with pytest.raises(ValueError):
        journal._current_read(ParserSDK(reply), "journal/key")
    assert reply["Body"].closed


@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Length": "2", "content-length": "2"},
        {"content-length": "2, 2"},
        {"content-length": "+2"},
        {"content-length": "02"},
        {"content-length": "3"},
        {"content-length": "2", "transfer-encoding": "chunked"},
        {"bad name": "x"},
        {"x-header": "a\nb"},
        {"x-header": "x" * 65537},
        {"x-header": 3},
        {"x-amz-version-id": "other"},
        {"etag": "other"},
        {"x-amz-delete-marker": "false"},
        {"content-encoding": "gzip"},
        {"content-encoding": "identity"},
        [],
        None,
    ],
)
def test_object_rejects_conflicting_or_malformed_headers(headers):
    reply = response()
    reply["ResponseMetadata"]["HTTPHeaders"] = headers
    with pytest.raises(ValueError):
        journal._current_read(ParserSDK(reply), "journal/key")
    assert reply["Body"].closed


@pytest.mark.parametrize("status", [True, 200.0, "200", 204, 301, 404])
def test_object_status_is_exact_integer(status):
    reply = response()
    reply["ResponseMetadata"]["HTTPStatusCode"] = status
    with pytest.raises(ValueError):
        journal._current_read(ParserSDK(reply), "journal/key")
    assert reply["Body"].closed


def test_object_rejects_tail_even_when_initial_read_matches_length():
    class Tail(io.BytesIO):
        def read(self, size):
            return super().read(2 if size > 1 else size)

    reply = response()
    reply["Body"] = Tail(b"{}tail")
    with pytest.raises(ValueError):
        journal._current_read(ParserSDK(reply), "journal/key")
    assert reply["Body"].closed


@pytest.mark.parametrize("include_key", [False, True])
def test_only_exact_no_such_key_parser_response(include_key):
    error = missing()
    if not include_key:
        del error["Error"]["Key"]
    sdk = ParserSDK(ClientError(error, "GetObject"))
    result = journal._current_read(sdk, "journal/key")
    assert result == {
        "state": "no_such_key_response",
        "reason": "no_such_key",
        "raw": None,
        "version_id": None,
        "etag": None,
    }
    assert len(sdk.calls) == 2
    assert "private diagnostic" not in repr(result)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("Error", "Code"), "404"),
        (("Error", "Code"), "NoSuchBucket"),
        (("Error", "Code"), "AccessDenied"),
        (("Error", "Key"), "journal/other"),
        (("Error", "Key"), None),
        (("Error", "VersionId"), None),
        (("Error", "DeleteMarker"), False),
        (("VersionId",), "v"),
        (("DeleteMarker",), True),
        (("ResponseMetadata", "HTTPStatusCode"), 403),
        (("ResponseMetadata", "HTTPStatusCode"), 404.0),
        (("ResponseMetadata", "HTTPHeaders", "x-amz-delete-marker"), "true"),
        (("ResponseMetadata", "HTTPHeaders", "x-amz-version-id"), "null"),
        (("ResponseMetadata", "HTTPHeaders", "content-length"), "2,3"),
        (("ResponseMetadata", "HTTPHeaders", "content-encoding"), "gzip"),
    ],
)
def test_ambiguous_error_never_means_missing(path, value):
    reply = missing()
    target = reply
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    with pytest.raises(ValueError):
        journal._current_read(ParserSDK(ClientError(reply, "GetObject")), "journal/key")


@pytest.mark.parametrize(
    "versioning",
    [
        {"ResponseMetadata": {"HTTPStatusCode": 200}, "Status": "Suspended"},
        {"ResponseMetadata": {"HTTPStatusCode": 200}},
        {"ResponseMetadata": {"HTTPStatusCode": 200.0}, "Status": "Enabled"},
        {"ResponseMetadata": {"HTTPStatusCode": 301}, "Status": "Enabled"},
    ],
)
def test_unverified_versioning_prevents_current_send(versioning):
    sdk = ParserSDK(ClientError(missing(), "GetObject"), versioning)
    with pytest.raises(ValueError):
        journal._current_read(sdk, "journal/key")
    assert sdk.calls == [("get_bucket_versioning", {})]


def test_generic_exception_is_not_a_no_such_key_response():
    with pytest.raises(RuntimeError):
        journal._current_read(ParserSDK(RuntimeError("NoSuchKey")), "journal/key")


def storage():
    ca, _ = certificate_material()
    binding = ObjectStoreBinding(
        storage_binding_id="fixture",
        endpoint_url="https://127.0.0.1:1",
        region="test",
        bucket="bucket",
        namespace="journal",
        access_key_id="unused",
        secret_access_key="private-secret",
    )
    return journal.JournalStorage(binding, ca, hashlib.sha256(ca).hexdigest())


def expiry():
    return datetime.now(UTC) + timedelta(seconds=30)


@pytest.mark.parametrize("cancel", [None, True, SimpleNamespace(is_set=lambda: False)])
def test_exact_cancellation_event_required(cancel):
    owner = storage()
    try:
        with pytest.raises(ValueError):
            owner.current_key("journal/key", expiry(), cancel_event=cancel)
    finally:
        assert owner.close()


def test_event_subclass_rejected():
    class Event(threading.Event):
        pass

    with pytest.raises(ValueError):
        storage().current_key("journal/key", expiry(), cancel_event=Event())


def test_pre_cancelled_operation_does_not_launch(monkeypatch):
    import subprocess

    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: pytest.fail("cancelled launch"))
    cancel = threading.Event()
    cancel.set()
    owner = storage()
    try:
        result = owner.current_key("journal/key", expiry(), cancel_event=cancel)
        assert (result.state, result.reason, result.local_quiescent) == (
            "unknown",
            "cancelled",
            True,
        )
        assert result.raw is result.version_id is result.etag is None
    finally:
        assert owner.close()


@pytest.mark.parametrize(
    "wire",
    [
        b"not-json",
        b"{}",
        b'{"state":"unknown","state":"object_response"}',
        b"x" * 32769,
        json.dumps(
            {
                "state": "object_response",
                "reason": "object",
                "raw": "",
                "version_id": "v",
                "etag": "e",
            }
        ).encode(),
        json.dumps(
            {
                "state": "no_such_key_response",
                "reason": "no_such_key",
                "raw": "eA==",
                "version_id": None,
                "etag": None,
            }
        ).encode(),
        json.dumps(
            {
                "state": "unknown",
                "reason": "cancelled",
                "raw": None,
                "version_id": None,
                "etag": None,
            }
        ).encode(),
        json.dumps(
            {
                "state": "unknown",
                "reason": "unknown",
                "raw": None,
                "version_id": None,
                "etag": None,
                "qualified": True,
            }
        ).encode(),
    ],
)
def test_parent_rejects_malformed_child_output(monkeypatch, wire):
    owner = storage()
    monkeypatch.setattr(owner._children, "run", lambda *_a, **_k: ChildResult(wire, True))
    result = owner.current_key("journal/key", expiry(), cancel_event=threading.Event())
    assert (result.state, result.reason) == ("unknown", "unknown")
    assert result.raw is result.version_id is result.etag is None


@pytest.mark.parametrize("kind", ["cleanup", "cancelled", "deadline"])
def test_local_lifecycle_vetoes_even_well_formed_child_output(monkeypatch, kind):
    owner, cancel = storage(), threading.Event()
    output = json.dumps(
        {
            "state": "object_response",
            "reason": "object",
            "raw": "eA==",
            "version_id": "v",
            "etag": "e",
        }
    ).encode()

    def run(_module, payload, _end, descriptors, **kwargs):
        import os

        assert kwargs["cancel_event"] is cancel
        assert payload["ca_fd"] in descriptors
        assert (
            hashlib.sha256(os.pread(payload["ca_fd"], 1048577, 0)).hexdigest() == owner._ca_sha256
        )
        assert payload["binding"]["ca_bundle"] is None
        if kind == "cancelled":
            cancel.set()
        elif kind == "deadline":
            monkeypatch.setattr(journal.time, "monotonic", lambda: _end + 1)
        return ChildResult(output, kind != "cleanup")

    monkeypatch.setattr(owner._children, "run", run)
    result = owner.current_key("journal/key", expiry(), cancel_event=cancel)
    assert (result.state, result.reason, result.local_quiescent) == (
        "unknown",
        kind,
        kind != "cleanup",
    )
    assert result.raw is result.version_id is result.etag is None


def test_unreaped_child_blocks_another_dispatch(monkeypatch):
    owner = storage()
    owner._children._unreaped.add(object())
    monkeypatch.setattr(owner._children, "run", lambda *_a, **_k: pytest.fail("unreaped dispatch"))
    with pytest.raises(ValueError):
        owner.current_key("journal/key", expiry(), cancel_event=threading.Event())
    owner._children._unreaped.clear()


def test_exact_fields_private_repr_slots_and_immutability():
    value = journal.CurrentKeyObservation(
        "object_response", "object", True, b"private-body", "private-version", "private-etag"
    )
    assert [f.name for f in fields(value)] == [
        "state",
        "reason",
        "local_quiescent",
        "raw",
        "version_id",
        "etag",
    ]
    assert not hasattr(value, "__dict__")
    assert "private-" not in repr(value)
    with pytest.raises(FrozenInstanceError):
        value.raw = b"changed"


@pytest.mark.parametrize(
    "changes",
    [
        {"state": "absent"},
        {"reason": "absent"},
        {"local_quiescent": 1},
        {"local_quiescent": False},
        {"reason": "cleanup"},
        {"raw": b"leak"},
        {"version_id": "leak"},
        {"etag": "leak"},
        {"state": "object_response", "reason": "object"},
    ],
)
def test_result_invariants(changes):
    values = dict(
        state="unknown",
        reason="unknown",
        local_quiescent=True,
        raw=None,
        version_id=None,
        etag=None,
    )
    values.update(changes)
    with pytest.raises(ValueError):
        journal.CurrentKeyObservation(**values)


@pytest.mark.parametrize("cancelled", [False, True])
def test_lifecycle_is_rechecked_after_decoding(monkeypatch, cancelled):
    owner, event = storage(), threading.Event()
    wire = json.dumps(
        {
            "state": "object_response",
            "reason": "object",
            "raw": "eA==",
            "version_id": "v",
            "etag": "e",
        }
    ).encode()
    monkeypatch.setattr(owner._children, "run", lambda *_a, **_k: ChildResult(wire, True))
    original = journal.CurrentKeyObservation

    def decoded(*args, **kwargs):
        result = original(*args, **kwargs)
        if result.state == "object_response":
            if cancelled:
                event.set()
            else:
                monkeypatch.setattr(journal.time, "monotonic", lambda: float("inf"))
        return result

    monkeypatch.setattr(journal, "CurrentKeyObservation", decoded)
    result = owner.current_key("journal/key", expiry(), cancel_event=event)
    assert (result.state, result.reason) == ("unknown", "cancelled" if cancelled else "deadline")
    assert result.raw is result.version_id is result.etag is None


@pytest.mark.parametrize("kind", ["truncated", "read_error", "non_bytes", "close_error"])
def test_body_failures_close_and_refuse_result(kind):
    class Body(io.BytesIO):
        def read(self, size):
            if kind == "read_error":
                raise OSError("private provider detail")
            if kind == "non_bytes":
                return bytearray(b"{}")
            return super().read(size)

        def close(self):
            super().close()
            if kind == "close_error":
                raise OSError("private provider detail")

    reply = response()
    reply["Body"] = Body(b"{" if kind == "truncated" else b"{}")
    with pytest.raises((ValueError, OSError)):
        journal._current_read(ParserSDK(reply), "journal/key")
    assert reply["Body"].closed


def test_identity_encoding_and_maximal_opaque_fields_are_accepted_by_parser():
    reply = response()
    reply["ContentEncoding"] = "identity"
    reply["VersionId"] = reply["ETag"] = "x" * 1024
    reply["ResponseMetadata"]["HTTPHeaders"].update(
        {
            "content-encoding": "identity",
            "x-amz-version-id": reply["VersionId"],
            "etag": reply["ETag"],
        }
    )
    result = journal._current_read(ParserSDK(reply), "journal/key")
    assert result["state"] == "object_response" and reply["Body"].closed


@pytest.mark.parametrize("stage", ["versioning", "object", "no_such_key"])
@pytest.mark.parametrize(
    "encoding",
    [
        "",
        "gzip",
        "identity",
        "chunked, gzip",
        "gzip, chunked",
        "chunked, chunked",
        "chunked;unexpected=1",
        "chunked garbage",
    ],
)
def test_malformed_transfer_encoding_is_rejected_without_content_length(stage, encoding):
    versioning = {"ResponseMetadata": {"HTTPStatusCode": 200}, "Status": "Enabled"}
    reply = response() if stage == "object" else missing()
    selected = versioning if stage == "versioning" else reply
    headers = selected["ResponseMetadata"].setdefault("HTTPHeaders", {})
    headers.pop("content-length", None)
    headers["transfer-encoding"] = encoding
    sdk = ParserSDK(reply if stage == "object" else ClientError(reply, "GetObject"), versioning)
    try:
        with pytest.raises(ValueError):
            journal._current_read(sdk, "journal/key")
        assert len(sdk.calls) == (1 if stage == "versioning" else 2)
        if stage == "object":
            assert reply["Body"].closed
    finally:
        if stage == "object":
            reply["Body"].close()


@pytest.mark.parametrize("failure", ["constructor", "close_error", "close_false"])
def test_peer_owner_always_closes_peer_when_storage_setup_or_cleanup_fails(
    monkeypatch, tmp_path, failure
):
    from tests.integration import test_journal_current_key as native

    seen = []
    original_error = RuntimeError("declared fixture failure")
    peer = SimpleNamespace(
        binding=object(),
        ca=b"inert",
        release=threading.Event(),
        close=lambda: seen.append("peer_closed"),
    )

    def construct(*args):
        seen.append("storage_constructor")
        if failure == "constructor":
            raise original_error

        def close():
            seen.append("storage_close")
            if failure == "close_error":
                raise original_error
            return False

        return SimpleNamespace(close=close)

    monkeypatch.setattr(native, "WitnessPeer", lambda *_a: peer)
    monkeypatch.setattr(native, "JournalStorage", construct)
    with (
        pytest.raises(AssertionError if failure == "close_false" else RuntimeError) as caught,
        native.peer_owner(None, tmp_path, monkeypatch),
    ):
        seen.append("body")
    if failure != "close_false":
        assert caught.value is original_error
    assert seen.count("peer_closed") == 1
    assert peer.release.is_set()
    assert seen == (
        ["storage_constructor", "peer_closed"]
        if failure == "constructor"
        else ["storage_constructor", "body", "storage_close", "peer_closed"]
    )


@pytest.mark.parametrize("encoding", ["chunked", "Chunked"])
@pytest.mark.parametrize("content_length", [False, True])
def test_single_chunked_framing_is_supported_but_cl_plus_te_is_refused(encoding, content_length):
    versioning = {
        "ResponseMetadata": {"HTTPStatusCode": 200, "HTTPHeaders": {"transfer-encoding": encoding}},
        "Status": "Enabled",
    }
    reply = missing()
    reply["ResponseMetadata"]["HTTPHeaders"]["transfer-encoding"] = encoding
    if content_length:
        reply["ResponseMetadata"]["HTTPHeaders"]["content-length"] = "0"
    sdk = ParserSDK(ClientError(reply, "GetObject"), versioning)
    if content_length:
        with pytest.raises(ValueError):
            journal._current_read(sdk, "journal/key")
    else:
        result = journal._current_read(sdk, "journal/key")
        assert (result["state"], result["reason"]) == ("no_such_key_response", "no_such_key")
        assert result["raw"] is result["version_id"] is result["etag"] is None
    assert len(sdk.calls) == 2


def test_peer_close_failure_keeps_original_constructor_failure_visible(monkeypatch, tmp_path):
    from tests.integration import test_journal_current_key as native

    original_error = RuntimeError("declared constructor failure")
    cleanup_error = RuntimeError("declared peer cleanup failure")
    seen = []

    def close():
        seen.append("peer_closed")
        raise cleanup_error

    peer = SimpleNamespace(binding=object(), ca=b"inert", release=threading.Event(), close=close)

    def construct(*args):
        raise original_error

    monkeypatch.setattr(native, "WitnessPeer", lambda *_a: peer)
    monkeypatch.setattr(native, "JournalStorage", construct)
    with pytest.raises(RuntimeError) as caught, native.peer_owner(None, tmp_path, monkeypatch):
        pytest.fail("constructor failure must not reach body")
    assert caught.value is cleanup_error and caught.value.__context__ is original_error
    assert seen == ["peer_closed"] and peer.release.is_set()


def memory_tls_client(context, server_context, hostname):
    """Two genuine OpenSSL endpoints in memory; no socket, listener or HTTP response."""
    import ssl

    client_in, client_out = ssl.MemoryBIO(), ssl.MemoryBIO()
    server_in, server_out = ssl.MemoryBIO(), ssl.MemoryBIO()
    client = context.wrap_bio(client_in, client_out, server_hostname=hostname)
    server = server_context.wrap_bio(server_in, server_out, server_side=True)
    completed = set()
    for _ in range(32):
        for name, endpoint in (("client", client), ("server", server)):
            if name not in completed:
                try:
                    endpoint.do_handshake()
                    completed.add(name)
                except ssl.SSLWantReadError:
                    pass
        for outgoing, incoming in ((client_out, server_in), (server_out, client_in)):
            data = outgoing.read()
            assert len(data) <= 65536
            if data:
                incoming.write(data)
        if completed == {"client", "server"}:
            assert not client.session_reused
            return SimpleNamespace(getpeercert=client.getpeercert, close=lambda: None)
    pytest.fail("Memory TLS handshake exceeded finite control bound")


def memory_tls_server(tmp_path, ca, private_key):
    import ssl

    certificate, key = tmp_path / "memory-server.pem", tmp_path / "memory-server.key"
    try:
        for path, raw in ((certificate, ca), (key, private_key)):
            path.write_bytes(raw)
            path.chmod(0o600)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate, key)
        return context
    finally:
        certificate.unlink(missing_ok=True)
        key.unlink(missing_ok=True)


def configured_tls_connection(transport, url):
    from urllib3.connection import _ssl_wrap_socket_and_match_hostname

    pool = transport._manager.connection_from_url(url)
    transport._setup_ssl_cert(pool, url, transport._verify)
    connection = pool._new_conn()
    try:
        return _ssl_wrap_socket_and_match_hostname(
            sock=None,
            cert_reqs=connection.cert_reqs,
            ssl_version=connection.ssl_version,
            ssl_minimum_version=connection.ssl_minimum_version,
            ssl_maximum_version=connection.ssl_maximum_version,
            ca_certs=connection.ca_certs,
            ca_cert_dir=connection.ca_cert_dir,
            ca_cert_data=connection.ca_cert_data,
            cert_file=connection.cert_file,
            key_file=connection.key_file,
            key_password=connection.key_password,
            assert_hostname=connection.assert_hostname,
            assert_fingerprint=connection.assert_fingerprint,
            server_hostname=connection.host,
            ssl_context=connection.ssl_context,
        )
    finally:
        connection.close()


def test_journal_anonymous_ca_survives_two_actual_trust_loads(monkeypatch, tmp_path):
    """Intervened offline TLS control, deliberately never a positive storage result."""
    import os
    import tempfile
    from dataclasses import asdict

    from urllib3.util import ssl_ as urllib_ssl

    ca, private_key = certificate_material()
    server = memory_tls_server(tmp_path, ca, private_key)
    successful, failures = [], []
    sdk_type = journal.S3IO
    binding = ObjectStoreBinding(
        storage_binding_id="fixture",
        endpoint_url="https://127.0.0.1:1",
        region="test",
        bucket="bucket",
        namespace="journal",
        access_key_id="unused",
        secret_access_key="unused",
    )

    def bridge(_socket, context, _tls_in_tls, hostname):
        return memory_tls_client(context, server, hostname)

    monkeypatch.setattr(urllib_ssl, "_ssl_wrap_socket_impl", bridge)

    def construct(bound, end):
        sdk = sdk_type(bound, end)

        def observe_trust(_method, **_arguments):
            transport = sdk.client._endpoint.http_session
            for _ in range(2):
                try:
                    result = configured_tls_connection(transport, bound.endpoint_url)
                    assert result.is_verified
                    successful.append(True)
                except Exception as error:
                    failures.append(type(error).__name__)
                    raise
            # Never manufacture a versioning or object response for the product.
            raise RuntimeError("Offline TLS boundary complete")

        sdk.call = observe_trust
        return sdk

    monkeypatch.setattr(journal, "S3IO", construct)
    monkeypatch.setattr(journal.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(journal.signal, "setitimer", lambda *_a: None)
    output = io.BytesIO()
    with tempfile.TemporaryFile() as descriptor:
        descriptor.write(ca)
        descriptor.flush()
        descriptor.seek(0)
        request = {
            "operation": "current_key",
            "binding": asdict(binding),
            "deadline": expiry().isoformat(),
            "ca_fd": descriptor.fileno(),
            "ca_sha256": hashlib.sha256(ca).hexdigest(),
            "key": "journal/key",
        }
        monkeypatch.setattr(
            journal.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode()))
        )
        monkeypatch.setattr(journal.sys, "stdout", SimpleNamespace(buffer=output))
        journal._child()
        offset = os.lseek(descriptor.fileno(), 0, os.SEEK_CUR)
    assert successful == [True, True], {
        "successful_loads": len(successful),
        "failures": failures,
        "offset": offset,
    }
    assert not failures and offset == 0
    assert json.loads(output.getvalue()) == {
        "state": "unknown",
        "reason": "unknown",
        "raw": None,
        "version_id": None,
        "etag": None,
    }


@pytest.mark.parametrize("fault", ["none", "wrong_ca", "wrong_hostname"])
def test_memory_ca_keeps_exact_roots_and_native_hostname_verification(monkeypatch, tmp_path, fault):
    import ssl
    import time
    from dataclasses import replace

    from botocore import httpsession
    from urllib3.exceptions import SSLError
    from urllib3.util import ssl_ as urllib_ssl
    from urllib3.util.ssl_match_hostname import CertificateError as HostnameError

    server_ca, private_key = certificate_material()
    trusted_ca = certificate_material()[0] if fault == "wrong_ca" else server_ca
    server = memory_tls_server(tmp_path, server_ca, private_key)
    bound = replace(
        storage().binding,
        endpoint_url="https://"
        + ("localhost" if fault == "wrong_hostname" else "127.0.0.1")
        + ":1",
    )

    def forbid(*_a, **_k):
        pytest.fail("Anonymous trust must not load a CA path or default roots")

    monkeypatch.setattr(ssl.SSLContext, "load_default_certs", forbid)
    monkeypatch.setattr(ssl.SSLContext, "set_default_verify_paths", forbid)
    monkeypatch.setattr(httpsession, "get_cert_path", forbid)
    original_load = ssl.SSLContext.load_verify_locations

    def load(context, cafile=None, capath=None, cadata=None):
        assert cafile is None and capath is None and cadata is not None
        return original_load(context, cadata=cadata)

    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", load)
    monkeypatch.setattr(
        urllib_ssl,
        "_ssl_wrap_socket_impl",
        lambda _sock, context, _nested, hostname: memory_tls_client(context, server, hostname),
    )
    sdk = journal.S3IO(bound, time.monotonic() + 30)
    try:
        sdk._bind_anonymous_ca(trusted_ca)
        transport = sdk.client._endpoint.http_session
        context = transport._manager.connection_pool_kw["ssl_context"]
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.get_ca_certs(binary_form=True) == [
            ssl.PEM_cert_to_DER_cert(trusted_ca.decode())
        ]
        if fault == "none":
            for _ in range(2):
                assert configured_tls_connection(transport, bound.endpoint_url).is_verified
        else:
            with pytest.raises((ssl.SSLError, HostnameError, SSLError)):
                configured_tls_connection(transport, bound.endpoint_url)
        assert context.get_ca_certs(binary_form=True) == [
            ssl.PEM_cert_to_DER_cert(trusted_ca.decode())
        ]
        assert sdk.sent == 0  # This control never sends an HTTP request.
    finally:
        sdk.client.close()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "bad",
    [None, "", b"", b"invalid PEM", b"x" * 1_048_577, b"PRIVATE KEY"],
    ids=["none", "text", "empty", "malformed", "oversized", "private_key"],
)
def test_anonymous_ca_rejects_invalid_or_unbounded_material(bad):
    import time

    from ai_support.s3_io import CustodyError

    sdk = journal.S3IO(storage().binding, time.monotonic() + 30)
    try:
        with pytest.raises(CustodyError, match="^Custody CA binding rejected$"):
            sdk._bind_anonymous_ca(bad)
        assert sdk.sent == 0 and not sdk.client._endpoint.http_session._manager.pools
    finally:
        sdk.client.close()


def test_anonymous_ca_refuses_preexisting_roots_and_rebinding():
    import time

    from ai_support.s3_io import CustodyError

    first, _ = certificate_material()
    other, _ = certificate_material()
    sdk = journal.S3IO(storage().binding, time.monotonic() + 30)
    try:
        sdk._bind_anonymous_ca(first)
        context = sdk.client._endpoint.http_session._manager.connection_pool_kw["ssl_context"]
        retained = context.get_ca_certs(binary_form=True)
        with pytest.raises(CustodyError, match="^Custody CA binding rejected$"):
            sdk._bind_anonymous_ca(other)
        assert context.get_ca_certs(binary_form=True) == retained
        assert sdk.sent == 0
    finally:
        sdk.client.close()


@pytest.mark.parametrize(
    "fault",
    [
        "verify_false",
        "cafile",
        "capath",
        "ca_data",
        "hostname_disabled",
        "fingerprint",
        "foreign_context",
    ],
)
def test_memory_ca_refuses_transport_overrides(fault):
    import ssl
    import time

    from ai_support.s3_io import CustodyError

    ca, _ = certificate_material()
    sdk = journal.S3IO(storage().binding, time.monotonic() + 30)
    try:
        sdk._bind_anonymous_ca(ca)
        transport = sdk.client._endpoint.http_session
        pool = transport._manager.connection_from_url(sdk.binding.endpoint_url)
        if fault == "cafile":
            pool.ca_certs = "/not-opened"
        elif fault == "capath":
            pool.ca_cert_dir = "/not-opened"
        elif fault == "ca_data":
            pool.conn_kw["ca_cert_data"] = ca.decode()
        elif fault == "hostname_disabled":
            pool.assert_hostname = False
        elif fault == "fingerprint":
            pool.assert_fingerprint = "not-used"
        elif fault == "foreign_context":
            pool.conn_kw["ssl_context"] = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with pytest.raises(CustodyError, match="^Custody CA transport rejected$"):
            transport._setup_ssl_cert(pool, sdk.binding.endpoint_url, fault != "verify_false")
        assert sdk.sent == 0
    finally:
        sdk.client.close()


def test_child_ca_digest_mismatch_prevents_sdk_construction(monkeypatch):
    import tempfile
    from dataclasses import asdict

    ca, _ = certificate_material()
    bound = storage().binding
    monkeypatch.setattr(journal, "S3IO", lambda *_a: pytest.fail("Digest mismatch reached SDK"))
    monkeypatch.setattr(journal.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(journal.signal, "setitimer", lambda *_a: None)
    with tempfile.TemporaryFile() as descriptor:
        descriptor.write(ca)
        descriptor.flush()
        request = {
            "operation": "current_key",
            "binding": asdict(bound),
            "deadline": expiry().isoformat(),
            "ca_fd": descriptor.fileno(),
            "ca_sha256": "0" * 64,
            "key": "journal/key",
        }
        monkeypatch.setattr(
            journal.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode()))
        )
        with pytest.raises(ValueError):
            journal._child()
