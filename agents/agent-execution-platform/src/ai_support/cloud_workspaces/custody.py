"""Private, one-send S3 custody for the explicit local upload profile.

There is no database or authorization here. Callers own durable dispatch claims,
capacity, spool lifetime and the no-delete fence for an unresolved remote writer.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import io
import json
import os
import re
import signal
import stat
import sys
import time
from dataclasses import asdict, replace
from datetime import UTC, datetime

from ai_support.s3_io import (
    S3IO,
    SDKChildOwner,
    _qualified_sdk,
    _remaining,
)
from ai_support.s3_io import (
    CustodyError as CustodyError,
)
from ai_support.s3_io import (
    ObjectStoreBinding as ObjectStoreBinding,
)
from ai_support.s3_io import (
    _bound_metadata as _bound_metadata,
)
from ai_support.upload_spool import VerifiedSpool

from .upload_types import (
    IO_CHUNK_BYTES,
    MAX_UPLOAD_BYTES,
    MEDIA_TYPES,
    TRANSFER_SECONDS,
    CustodyObservation,
    DeleteObservation,
    PutObservation,
    StorageVersion,
    VerifiedCustody,
    WriteIntent,
)

_ID = re.compile(r"[a-f0-9]{32}")
_HASH = re.compile(r"[a-f0-9]{64}")


def _version(value: StorageVersion, binding: ObjectStoreBinding) -> None:
    if (
        type(value) is not StorageVersion
        or value.storage_binding_id != binding.storage_binding_id
        or not (type(value.object_id) is str and _ID.fullmatch(value.object_id))
        or type(value.provider_version_id) is not str
        or not 1 <= len(value.provider_version_id) <= 1024
        or (
            value.provider_version_id == "null"
            or any(ord(c) < 33 or ord(c) > 126 for c in value.provider_version_id)
        )
    ):
        raise CustodyError("Invalid storage version")


def _intent(value: WriteIntent, binding: ObjectStoreBinding) -> None:
    if type(value) is not WriteIntent or value.storage_binding_id != binding.storage_binding_id:
        raise CustodyError("Invalid write intent")
    if (
        any(
            type(x) is not str or not _ID.fullmatch(x)
            for x in (value.object_id, value.operation_id)
        )
        or any(
            type(x) is not str or not _HASH.fullmatch(x)
            for x in (value.intent_digest, value.expected_sha256)
        )
        or type(value.expected_bytes) is not int
        or not 0 <= value.expected_bytes <= MAX_UPLOAD_BYTES
        or value.media_type not in MEDIA_TYPES
    ):
        raise CustodyError("Invalid write intent")


def _deadline(value: datetime) -> float:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise CustodyError("Invalid custody deadline")
    remaining = (value - datetime.now(UTC)).total_seconds()
    if not 0 < remaining <= TRANSFER_SECONDS:
        raise CustodyError("Expired or excessive custody deadline")
    return time.monotonic() + remaining


def _descriptor(fd: int, *, writable: bool) -> os.stat_result:
    if type(fd) is not int or fd < 0:
        raise CustodyError("Invalid custody spool")
    try:
        info = os.fstat(fd)
        access = fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE
    except OSError:
        raise CustodyError("Invalid custody spool") from None
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or info.st_nlink > 1
        or (
            (writable and (access not in {os.O_WRONLY, os.O_RDWR} or info.st_size != 0))
            or (not writable and access != os.O_RDONLY)
        )
    ):
        raise CustodyError("Invalid custody spool")
    return info


def _fingerprint(info: os.stat_result) -> tuple:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class _Source(io.RawIOBase):
    """Independent position over an API-owned descriptor; dup alone is unsafe."""

    def __init__(self, spool: VerifiedSpool, deadline: float):
        self.spool, self.deadline, self.position = spool, deadline, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        position = offset + (
            0 if whence == 0 else self.position if whence == 1 else self.spool.bytes
        )
        if whence not in {0, 1, 2} or not 0 <= position <= self.spool.bytes:
            raise CustodyError("Invalid custody spool position")
        self.position = position
        return position

    def read(self, size=-1):
        _remaining(self.deadline)
        size = min(
            IO_CHUNK_BYTES, self.spool.bytes - self.position, size if size >= 0 else IO_CHUNK_BYTES
        )
        data = os.pread(self.spool.fd, size, self.position)
        self.position += len(data)
        return data


def _source(spool: VerifiedSpool, intent: WriteIntent, deadline: float) -> tuple[_Source, tuple]:
    if (
        type(spool) is not VerifiedSpool
        or spool.bytes != intent.expected_bytes
        or spool.sha256 != intent.expected_sha256
    ):
        raise CustodyError("Invalid custody spool")
    before = _descriptor(spool.fd, writable=False)
    if before.st_size != intent.expected_bytes:
        raise CustodyError("Custody spool length mismatch")
    source = _Source(spool, deadline)
    digest = hashlib.sha256()
    while data := source.read(IO_CHUNK_BYTES):
        digest.update(data)
    if digest.hexdigest() != intent.expected_sha256 or _fingerprint(before) != _fingerprint(
        os.fstat(spool.fd)
    ):
        raise CustodyError("Custody spool integrity mismatch")
    source.seek(0)
    return source, _fingerprint(before)


def _metadata(intent: WriteIntent) -> dict[str, str]:
    return {
        "aep-operation": intent.operation_id,
        "aep-intent": intent.intent_digest,
        "aep-sha256": intent.expected_sha256,
    }


class _S3(S3IO):
    """Workspace-specific records over the shared fixed SDK client."""

    def key(self, object_id):
        return self.binding.namespace + "/objects/" + object_id

    def storage_version(self, object_id, observed):
        result = StorageVersion(
            storage_binding_id=self.binding.storage_binding_id,
            object_id=object_id,
            provider_version_id=observed,
        )
        _version(result, self.binding)
        return result

    def put_once(self, intent, spool):
        source, fingerprint = _source(spool, intent, self.deadline)
        response = self.call(
            "put_object",
            Key=self.key(intent.object_id),
            Body=source,
            ContentLength=intent.expected_bytes,
            ContentType=intent.media_type,
            ChecksumSHA256=base64.b64encode(bytes.fromhex(intent.expected_sha256)).decode(),
            Metadata=_metadata(intent),
            IfNoneMatch="*",
        )
        if fingerprint != _fingerprint(os.fstat(spool.fd)):
            return PutObservation(state="unknown", dispatched=True, blocking_code="spool_changed")
        version = self.storage_version(intent.object_id, response.get("VersionId"))
        return PutObservation(state="candidate", dispatched=True, version=version)

    def recover(self, intent, destination_fd):
        head = self.call("head_object", Key=self.key(intent.object_id))
        versions = self.call("list_object_versions", Prefix=self.key(intent.object_id), MaxKeys=2)
        entries = versions.get("Versions", [])
        if (
            versions.get("IsTruncated") is not False
            or versions.get("DeleteMarkers")
            or len(entries) != 1
            or (
                entries[0].get("Key") != self.key(intent.object_id)
                or entries[0].get("IsLatest") is not True
            )
        ):
            return CustodyObservation(
                state="ambiguous", blocking_code="version_discovery_ambiguous"
            )
        version = self.storage_version(intent.object_id, entries[0].get("VersionId"))
        if version.provider_version_id != head.get("VersionId"):
            return CustodyObservation(state="unknown", blocking_code="version_discovery_changed")
        return self.read(intent, version, destination_fd)

    def read(self, intent, version, destination_fd):
        before = _descriptor(destination_fd, writable=True)
        response = self.call(
            "get_object", Key=self.key(version.object_id), VersionId=version.provider_version_id
        )
        body = response["Body"]
        try:
            if (
                response.get("VersionId") != version.provider_version_id
                or response.get("ContentType") != intent.media_type
                or (
                    response.get("ContentLength") != intent.expected_bytes
                    or response.get("Metadata") != _metadata(intent)
                )
            ):
                return CustodyObservation(
                    state="mismatch", blocking_code="custody_metadata_mismatch"
                )
            digest, length = hashlib.sha256(), 0
            while True:
                # The SDK may release its socket when the last declared byte is
                # consumed. Do not retune that closed socket for the EOF read.
                # Its configured read timeout and the child wall timer remain.
                _remaining(self.deadline)
                data = body.read(min(IO_CHUNK_BYTES, intent.expected_bytes - length + 1))
                if not data:
                    break
                length += len(data)
                if length > intent.expected_bytes:
                    return CustodyObservation(
                        state="mismatch", blocking_code="custody_length_mismatch"
                    )
                digest.update(data)
                view, offset = memoryview(data), length - len(data)
                while view:
                    written = os.pwrite(destination_fd, view, offset)
                    if written <= 0:
                        raise CustodyError("Custody spool write failed")
                    view, offset = view[written:], offset + written
            after = os.fstat(destination_fd)
            if (
                (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)
                or after.st_size != length
                or (length != intent.expected_bytes or digest.hexdigest() != intent.expected_sha256)
            ):
                return CustodyObservation(
                    state="mismatch", blocking_code="custody_integrity_mismatch"
                )
            os.fsync(destination_fd)
            return CustodyObservation(
                state="verified",
                custody=VerifiedCustody(
                    version=version,
                    operation_id=intent.operation_id,
                    intent_digest=intent.intent_digest,
                    sha256=digest.hexdigest(),
                    bytes=length,
                    media_type=intent.media_type,
                ),
            )
        finally:
            body.close()

    def delete_exact(self, version):
        from botocore.exceptions import ClientError  # type: ignore[import-untyped]

        self.call(
            "delete_object", Key=self.key(version.object_id), VersionId=version.provider_version_id
        )
        try:
            self.call(
                "head_object",
                Key=self.key(version.object_id),
                VersionId=version.provider_version_id,
            )
        except ClientError as error:
            if error.response.get("ResponseMetadata", {}).get(
                "HTTPStatusCode"
            ) == 404 and error.response.get("Error", {}).get("Code") in {
                "404",
                "NoSuchVersion",
                "NoSuchKey",
                "NotFound",
            }:
                return DeleteObservation(state="absent")
            raise
        return DeleteObservation(state="still_present", blocking_code="exact_version_still_present")


class S3Custody:
    """Local qualification adapter. Every operation has a separate bounded child.

    A positive local_quiescent result concerns only the owned SDK process. A PUT
    with an uncertain response may still be executing at the object store. The
    caller must retain its durable writer fence even after local process cleanup.
    """

    def __init__(self, binding: ObjectStoreBinding):
        if type(binding) is not ObjectStoreBinding:
            raise CustodyError("Invalid object-store binding")
        binding.validate()
        _qualified_sdk()
        self.binding = binding
        self._children = SDKChildOwner()

    def put_once(
        self, intent: WriteIntent, spool: VerifiedSpool, deadline: datetime
    ) -> PutObservation:
        try:
            _intent(intent, self.binding)
            end = _deadline(deadline)
            if (
                type(spool) is not VerifiedSpool
                or type(spool.bytes) is not int
                or (spool.bytes != intent.expected_bytes or spool.sha256 != intent.expected_sha256)
            ):
                raise CustodyError("Invalid custody spool")
            _descriptor(spool.fd, writable=False)
        except (CustodyError, OSError):
            return PutObservation(
                state="rejected",
                dispatched=False,
                local_quiescent=True,
                blocking_code="put_preflight_refused",
            )
        return self._run("put", intent, spool.fd, deadline, end, spool=spool)

    def recover(
        self, intent: WriteIntent, destination_fd: int, deadline: datetime
    ) -> CustodyObservation:
        try:
            _intent(intent, self.binding)
            end = _deadline(deadline)
            _descriptor(destination_fd, writable=True)
        except (CustodyError, OSError):
            return CustodyObservation(
                state="unavailable", local_quiescent=True, blocking_code="read_preflight_refused"
            )
        return self._run("recover", intent, destination_fd, deadline, end)

    def read_verified(
        self, custody: VerifiedCustody, destination_fd: int, deadline: datetime
    ) -> CustodyObservation:
        try:
            if type(custody) is not VerifiedCustody:
                raise CustodyError("Invalid custody record")
            _version(custody.version, self.binding)
            intent = WriteIntent(
                storage_binding_id=custody.version.storage_binding_id,
                object_id=custody.version.object_id,
                operation_id=custody.operation_id,
                intent_digest=custody.intent_digest,
                expected_sha256=custody.sha256,
                expected_bytes=custody.bytes,
                media_type=custody.media_type,
            )
            _intent(intent, self.binding)
            end = _deadline(deadline)
            _descriptor(destination_fd, writable=True)
        except (CustodyError, OSError):
            return CustodyObservation(
                state="unavailable", local_quiescent=True, blocking_code="read_preflight_refused"
            )
        return self._run("read", intent, destination_fd, deadline, end, version=custody.version)

    def delete_exact(self, version: StorageVersion, deadline: datetime) -> DeleteObservation:
        try:
            _version(version, self.binding)
            end = _deadline(deadline)
        except (CustodyError, OSError):
            return DeleteObservation(
                state="unknown", local_quiescent=True, blocking_code="delete_preflight_refused"
            )
        return self._run("delete", None, None, deadline, end, version=version)

    def close(self) -> bool:
        """Reap only this adapter's previously unresolved children, never resources."""
        return self._children.close()

    def _run(self, operation, intent, fd, deadline, end, *, spool=None, version=None):
        kind = (
            PutObservation
            if operation == "put"
            else DeleteObservation
            if operation == "delete"
            else CustodyObservation
        )
        payload = {
            "operation": operation,
            "binding": asdict(self.binding),
            "deadline": deadline.isoformat(),
            "intent": asdict(intent) if intent else None,
            "fd": fd,
            "spool": asdict(spool) if spool else None,
            "version": asdict(version) if version else None,
        }
        if len(json.dumps(payload, separators=(",", ":")).encode()) > 32 * 1024:
            return kind(
                state="unknown", local_quiescent=True, blocking_code="custody_control_bound"
            )
        observation = self._children.run(
            "ai_support.cloud_workspaces.custody",
            payload,
            end,
            () if fd is None else (fd,),
        )
        result = kind(state="unknown", blocking_code="custody_operation_unknown")
        try:
            output = observation.output
            if output is not None and len(output) <= 16 * 1024:
                record = json.loads(output)
                if record.get("version") is not None:
                    record["version"] = StorageVersion(**record["version"])
                if record.get("custody") is not None:
                    record["custody"]["version"] = StorageVersion(**record["custody"]["version"])
                    record["custody"] = VerifiedCustody(**record["custody"])
                result = kind(**record)
        except (ValueError, TypeError):
            pass
        return replace(result, local_quiescent=observation.local_quiescent)


def _child() -> None:
    """Fixed private exec entry, never a caller-selected command or general worker."""
    # A parent crash cannot leave indefinite SDK I/O. SIGALRM's default action
    # terminates this exact child even during blocking C/socket operations.
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL, TRANSFER_SECONDS)
    import logging

    logging.disable(logging.CRITICAL)
    raw = sys.stdin.buffer.read(32 * 1024 + 1)
    if len(raw) > 32 * 1024:
        return
    request = json.loads(raw)
    deadline = _deadline(datetime.fromisoformat(request["deadline"]))
    signal.setitimer(signal.ITIMER_REAL, _remaining(deadline))
    binding = ObjectStoreBinding.from_mapping(request["binding"])
    operation = request["operation"]
    result_type = (
        PutObservation
        if operation == "put"
        else DeleteObservation
        if operation == "delete"
        else CustodyObservation
    )
    result = result_type(state="unknown", blocking_code="custody_operation_unknown")
    sdk = None
    try:
        sdk = _S3(binding, deadline)
        intent = WriteIntent(**request["intent"]) if request["intent"] else None
        version = StorageVersion(**request["version"]) if request["version"] else None
        if intent is not None:
            _intent(intent, binding)
        if version is not None:
            _version(version, binding)
        if operation == "put":
            result = sdk.put_once(intent, VerifiedSpool(**request["spool"]))
        elif operation == "recover":
            result = sdk.recover(intent, request["fd"])
        elif operation == "read":
            result = sdk.read(intent, version, request["fd"])
        elif operation == "delete":
            result = sdk.delete_exact(version)
    except Exception:
        # Service errors can contain credentials, locators and uploaded metadata.
        # They are never printed or forwarded through this private protocol.
        if operation == "put" and sdk is not None and sdk.sent == 0:
            result = PutObservation(
                state="rejected", dispatched=False, blocking_code="put_preflight_refused"
            )
    finally:
        if sdk is not None:
            sdk.client.close()
    sys.stdout.buffer.write(json.dumps(asdict(result), separators=(",", ":")).encode())
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        _child()
    except Exception:
        # Malformed private control messages are refused without an exception log.
        sys.exit(1)
