"""Finite journal-only S3 operations over the shared owned SDK process boundary."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import signal
import ssl
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime

from ai_support.contracts import strict_json
from ai_support.s3_io import S3IO, ObjectStoreBinding, SDKChildOwner, _qualified_sdk, _remaining

from .inputs import LocalOperatorError, require

RECORD_BYTES = 16_384
JOURNAL_SECONDS = 60


def deadline(value: datetime) -> float:
    require(type(value) is datetime and value.tzinfo is not None and value.utcoffset() is not None)
    remaining = (value - datetime.now(UTC)).total_seconds()
    require(0 < remaining <= JOURNAL_SECONDS)
    return time.monotonic() + remaining


def opaque(value, maximum=1024):
    require(type(value) is str and 1 <= len(value) <= maximum)
    require(all(32 <= ord(c) <= 126 for c in value))
    return value


def version(value):
    opaque(value)
    require(value != "null")
    return value


def key(value, prefix):
    require(type(value) is str and len(value.encode("utf-8")) <= 1024)
    require(value.startswith(prefix + "/"))
    require(re.fullmatch(r"[A-Za-z0-9_/-]+", value) is not None)
    return value


@dataclass(frozen=True, slots=True, repr=False)
class StorageObservation:
    state: str
    local_quiescent: bool
    raw: bytes | None = None
    version_id: str | None = None
    etag: str | None = None


class JournalStorage:
    """No DELETE, list, unconditional write, retry or caller-supplied transport."""

    def __init__(self, binding: ObjectStoreBinding, ca: bytes, ca_sha256: str):
        require(type(binding) is ObjectStoreBinding)
        binding.validate()
        require(binding.endpoint_url.startswith("https://"))
        require(type(ca) is bytes and 0 < len(ca) <= 1_048_576)
        require(hashlib.sha256(ca).hexdigest() == ca_sha256)
        require(b"PRIVATE KEY" not in ca)
        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_verify_locations(cadata=ca.decode("ascii"))
            require(context.cert_store_stats()["x509_ca"] > 0)
        except (ValueError, UnicodeError, ssl.SSLError):
            raise LocalOperatorError("Journal CA rejected") from None
        _qualified_sdk()
        self.binding = binding
        self._ca = ca
        self._ca_sha256 = ca_sha256
        self._children = SDKChildOwner()

    def __repr__(self):
        return "<PrivateJournalStorage>"

    def close(self):
        return self._children.close()

    def _run(self, operation, expires, **fields):
        end = deadline(expires)
        require(not self._children._unreaped)
        # Anonymous owned descriptor keeps the exact supplied trust bytes stable
        # across child dispatch without an ambient or replaceable CA path.
        with tempfile.TemporaryFile() as ca:
            ca.write(self._ca)
            ca.flush()
            ca.seek(0)
            payload = {
                "operation": operation,
                "binding": asdict(replace(self.binding, ca_bundle=None)),
                "deadline": expires.isoformat(),
                "ca_fd": ca.fileno(),
                "ca_sha256": self._ca_sha256,
                **fields,
            }
            observed = self._children.run(
                "ai_support.local_operators.journal_storage", payload, end, (ca.fileno(),)
            )
        try:
            require(observed.output is not None)
            value = strict_json(observed.output, max_bytes=32 * 1024)
            require(type(value) is dict and set(value) == {"state", "raw", "version_id", "etag"})
            require(value["state"] in {"verified", "conflict", "unknown", "rejected"})
            raw = (
                base64.b64decode(value["raw"], validate=True) if value["raw"] is not None else None
            )
            require(raw is None or len(raw) <= RECORD_BYTES)
            if value["version_id"] is not None:
                version(value["version_id"])
            if value["etag"] is not None:
                opaque(value["etag"])
            return StorageObservation(
                value["state"], observed.local_quiescent, raw, value["version_id"], value["etag"]
            )
        except (ValueError, TypeError, KeyError):
            return StorageObservation("unknown", observed.local_quiescent)

    def versioning(self, expires):
        return self._run("versioning", expires)

    def get(self, object_key, expires, *, version_id=None):
        key(object_key, self.binding.namespace)
        if version_id is not None:
            version(version_id)
        return self._run("get", expires, key=object_key, version_id=version_id)

    def put(self, object_key, raw, expires, *, etag=None, create=False):
        key(object_key, self.binding.namespace)
        require(type(raw) is bytes and 0 < len(raw) <= RECORD_BYTES)
        require(type(create) is bool and create == (etag is None))
        if etag is not None:
            opaque(etag)
        return self._run(
            "put",
            expires,
            key=object_key,
            raw=base64.b64encode(raw).decode("ascii"),
            etag=etag,
            create=create,
        )


def _child():
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL, JOURNAL_SECONDS)
    logging.disable(logging.CRITICAL)
    raw = sys.stdin.buffer.read(64 * 1024 + 1)
    require(len(raw) <= 64 * 1024)
    request = strict_json(raw, max_bytes=64 * 1024)
    common = {"operation", "binding", "deadline", "ca_fd", "ca_sha256"}
    extra = {
        "versioning": set(),
        "get": {"key", "version_id"},
        "put": {"key", "raw", "etag", "create"},
    }
    require(type(request) is dict and request.get("operation") in extra)
    require(set(request) == common | extra[request["operation"]])
    end = deadline(datetime.fromisoformat(request["deadline"]))
    signal.setitimer(signal.ITIMER_REAL, _remaining(end))
    binding = ObjectStoreBinding.from_mapping(request["binding"])
    require(binding.endpoint_url.startswith("https://") and binding.ca_bundle is None)
    fd = request["ca_fd"]
    require(type(fd) is int and fd > 2)
    ca = os.pread(fd, 1_048_577, 0)
    require(0 < len(ca) <= 1_048_576 and hashlib.sha256(ca).hexdigest() == request["ca_sha256"])
    # The inherited descriptor is private and its exact contents were checked.
    binding = replace(binding, ca_bundle="/dev/fd/" + str(fd))
    result = {"state": "unknown", "raw": None, "version_id": None, "etag": None}
    sdk = None
    try:
        sdk = S3IO(binding, end)
        operation = request["operation"]
        if operation == "versioning":
            response = sdk.call("get_bucket_versioning")
            require(response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 200)
            require(response.get("Status") == "Enabled")
        elif operation == "get":
            object_key = key(request["key"], binding.namespace)
            arguments = {"Key": object_key}
            if request["version_id"] is not None:
                arguments["VersionId"] = version(request["version_id"])
            response = sdk.call("get_object", **arguments)
            body = response["Body"]
            try:
                require(response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 200)
                size = response.get("ContentLength")
                require(type(size) is int and 0 < size <= RECORD_BYTES)
                require(response.get("ContentEncoding") in (None, "identity"))
                value = body.read(RECORD_BYTES + 1)
                require(len(value) == size and not body.read(1))
                result.update(raw=base64.b64encode(value).decode("ascii"))
                result["version_id"] = version(response.get("VersionId"))
                result["etag"] = opaque(response.get("ETag"))
                require(
                    request["version_id"] is None or request["version_id"] == result["version_id"]
                )
            finally:
                body.close()
        else:
            object_key = key(request["key"], binding.namespace)
            value = base64.b64decode(request["raw"], validate=True)
            require(0 < len(value) <= RECORD_BYTES)
            require(
                type(request["create"]) is bool and request["create"] == (request["etag"] is None)
            )
            condition = (
                {"IfNoneMatch": "*"} if request["create"] else {"IfMatch": opaque(request["etag"])}
            )
            response = sdk.call(
                "put_object",
                Key=object_key,
                Body=value,
                ContentLength=len(value),
                ContentType="application/json",
                **condition,
            )
            require(response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 200)
            result["version_id"] = version(response.get("VersionId"))
            result["etag"] = opaque(response.get("ETag"))
        _remaining(end)
        result["state"] = "verified"
    except Exception as error:
        from botocore.exceptions import ClientError  # type: ignore[import-untyped]

        if isinstance(error, ClientError) and error.response.get("ResponseMetadata", {}).get(
            "HTTPStatusCode"
        ) in (409, 412):
            result["state"] = "conflict"
        elif request["operation"] == "put" and sdk is not None and sdk.sent == 0:
            result["state"] = "rejected"
    finally:
        if sdk is not None:
            sdk.client.close()
    sys.stdout.buffer.write(json.dumps(result, separators=(",", ":")).encode())
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        _child()
    except Exception:
        sys.exit(1)
