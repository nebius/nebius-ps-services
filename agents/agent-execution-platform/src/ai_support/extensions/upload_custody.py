"""One-send, bounded S3 custody for inert extension archives.

The API owns durable authority, claims, capacity and spool lifetime. A reaped
SDK child is not evidence that a remote PUT has stopped.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import io
import json
import logging
import os
import re
import signal
import stat
import sys
import time
from dataclasses import asdict, replace
from datetime import UTC, datetime

from ai_support.contracts import canonical_json, strict_json
from ai_support.extensions.installation_types import (
    CARRIER_BYTES,
    MANIFEST_BYTES,
    PackageObservation,
    check_summary,
)
from ai_support.extensions.package_validation import (
    inspect_upload_package,
    project_instruction_inventory,
)
from ai_support.extensions.qualification_types import (
    QUALIFICATION_RESPONSE_BYTES,
    QUALIFICATION_SCOPE,
    QualificationObservation,
    check_qualification_summary,
)
from ai_support.extensions.upload_types import (
    IO_CHUNK_BYTES,
    MAX_BYTES,
    TRANSFER_SECONDS,
    Observation,
    UploadIntent,
)
from ai_support.s3_io import (
    S3IO,
    CustodyError,
    ObjectStoreBinding,
    SDKChildOwner,
    _qualified_sdk,
    _remaining,
)
from ai_support.upload_spool import VerifiedSpool


def validate_intent(intent):
    if (
        type(intent) is not UploadIntent
        or type(intent.artifact_id) is not str
        or re.fullmatch(r"[a-f0-9]{32}", intent.artifact_id) is None
        or any(
            type(value) is not str or re.fullmatch(r"[a-f0-9]{64}", value) is None
            for value in (intent.sha256, intent.scope_digest)
        )
        or type(intent.size_bytes) is not int
        or not 1 <= intent.size_bytes <= MAX_BYTES
    ):
        raise CustodyError("Invalid extension custody intent")


def validate_version(version):
    if (
        type(version) is not str
        or not 1 <= len(version) <= 1024
        or version == "null"
        or any(ord(c) < 33 or ord(c) > 126 for c in version)
    ):
        raise CustodyError("Invalid extension object version")


def deadline_end(deadline, *, maximum=TRANSFER_SECONDS):
    if type(deadline) is not datetime or deadline.tzinfo is None:
        raise CustodyError("Invalid extension deadline")
    remaining = (deadline - datetime.now(UTC)).total_seconds()
    if not 0 < remaining <= maximum:
        raise CustodyError("Invalid extension deadline")
    return time.monotonic() + remaining


def fingerprint(fd):
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or info.st_nlink != 1
        or fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY
    ):
        raise CustodyError("Invalid extension spool")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class Source(io.RawIOBase):
    def __init__(self, spool, end):
        self.spool, self.end, self.position = spool, end, 0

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
        if whence not in (0, 1, 2) or not 0 <= position <= self.spool.bytes:
            raise CustodyError("Invalid extension spool offset")
        self.position = position
        return position

    def read(self, size=-1):
        _remaining(self.end)
        size = min(
            IO_CHUNK_BYTES, self.spool.bytes - self.position, size if size >= 0 else IO_CHUNK_BYTES
        )
        value = os.pread(self.spool.fd, size, self.position)
        self.position += len(value)
        return value


def read_manifest(manifest, end):
    """Read the bounded sealed descriptor without taking its cleanup ownership."""
    if type(manifest) is not VerifiedSpool or not 1 <= manifest.bytes <= MANIFEST_BYTES:
        raise CustodyError("Invalid manifest custody")
    before = fingerprint(manifest.fd)
    source, raw = Source(manifest, end), bytearray()
    while chunk := source.read():
        raw.extend(chunk)
        if len(raw) > MANIFEST_BYTES:
            raise CustodyError("Invalid manifest size")
    if (
        len(raw) != manifest.bytes
        or hashlib.sha256(raw).hexdigest() != manifest.sha256
        or before != fingerprint(manifest.fd)
    ):
        raise CustodyError("Manifest custody changed")
    return bytes(raw), before


class Storage(S3IO):
    def key(self, intent):
        return self.binding.namespace + "/extensions/" + intent.artifact_id

    @staticmethod
    def metadata(intent):
        return {
            "aep-artifact": intent.artifact_id,
            "aep-scope": intent.scope_digest,
            "aep-sha256": intent.sha256,
        }

    def put(self, intent, spool):
        if type(spool) is not VerifiedSpool or (spool.bytes, spool.sha256) != (
            intent.size_bytes,
            intent.sha256,
        ):
            raise CustodyError("Invalid extension spool")
        before = fingerprint(spool.fd)
        source, digest = Source(spool, self.deadline), hashlib.sha256()
        while chunk := source.read():
            digest.update(chunk)
        if (
            before[2] != intent.size_bytes
            or digest.hexdigest() != intent.sha256
            or before != fingerprint(spool.fd)
        ):
            raise CustodyError("Extension spool changed")
        source.seek(0)
        # Versioning is a precondition; a suspended/unversioned bucket is refused.
        if self.call("get_bucket_versioning").get("Status") != "Enabled":
            return Observation(sent=False)
        response = self.call(
            "put_object",
            Key=self.key(intent),
            Body=source,
            ContentLength=intent.size_bytes,
            ContentType="application/zip",
            ChecksumSHA256=base64.b64encode(bytes.fromhex(intent.sha256)).decode(),
            Metadata=self.metadata(intent),
            IfNoneMatch="*",
        )
        version = response.get("VersionId")
        validate_version(version)
        if before != fingerprint(spool.fd):
            return Observation(sent=True)
        # A completed PUT response settles this single writer, but custody is
        # separately checked by the parent through an independent child GET.
        return Observation(sent=True, version=version)

    def verify(self, intent, version):
        if version is None:
            head = self.call("head_object", Key=self.key(intent))
            listed = self.call("list_object_versions", Prefix=self.key(intent), MaxKeys=2)
            rows = listed.get("Versions", [])
            if (
                listed.get("IsTruncated") is not False
                or listed.get("DeleteMarkers")
                or len(rows) != 1
                or rows[0].get("Key") != self.key(intent)
                or rows[0].get("IsLatest") is not True
                or rows[0].get("VersionId") != head.get("VersionId")
            ):
                return Observation()
            version = rows[0].get("VersionId")
        validate_version(version)
        response = self.call("get_object", Key=self.key(intent), VersionId=version)
        body = response["Body"]
        try:
            if (
                response.get("VersionId") != version
                or response.get("ContentType") != "application/zip"
                or response.get("ContentLength") != intent.size_bytes
                or response.get("Metadata") != self.metadata(intent)
            ):
                return Observation()
            length, digest = 0, hashlib.sha256()
            while True:
                _remaining(self.deadline)
                chunk = body.read(min(IO_CHUNK_BYTES, intent.size_bytes - length + 1))
                if not chunk:
                    break
                length += len(chunk)
                if length > intent.size_bytes:
                    return Observation()
                digest.update(chunk)
            return Observation(
                version=version,
                verified=length == intent.size_bytes and digest.hexdigest() == intent.sha256,
            )
        finally:
            body.close()

    def delete(self, intent, version):
        from botocore.exceptions import ClientError  # type: ignore[import-untyped]

        validate_version(version)
        self.call("delete_object", Key=self.key(intent), VersionId=version)
        try:
            self.call("head_object", Key=self.key(intent), VersionId=version)
        except ClientError as error:
            if error.response.get("ResponseMetadata", {}).get(
                "HTTPStatusCode"
            ) == 404 and error.response.get("Error", {}).get("Code") in {
                "404",
                "NoSuchVersion",
                "NoSuchKey",
                "NotFound",
            }:
                return Observation(absent=True)
            raise
        return Observation()

    def _inspect_package(self, intent, version, manifest):
        """Read one exact immutable carrier and inspect in this finite child."""
        validate_version(version)
        if (
            type(manifest) is not VerifiedSpool
            or not 1 <= manifest.bytes <= MANIFEST_BYTES
            or not 1 <= intent.size_bytes <= CARRIER_BYTES
        ):
            return PackageObservation(code="extension_invalid_package")
        raw_manifest, before = read_manifest(manifest, self.deadline)
        response = self.call("get_object", Key=self.key(intent), VersionId=version)
        body = response["Body"]
        carrier = bytearray()
        try:
            if (
                response.get("VersionId") != version
                or response.get("ContentType") != "application/zip"
                or response.get("ContentLength") != intent.size_bytes
                or response.get("Metadata") != self.metadata(intent)
            ):
                return PackageObservation(code="extension_custody_unavailable")
            while True:
                _remaining(self.deadline)
                chunk = body.read(min(IO_CHUNK_BYTES, intent.size_bytes - len(carrier) + 1))
                if not chunk:
                    break
                carrier.extend(chunk)
                if len(carrier) > intent.size_bytes:
                    return PackageObservation(code="extension_custody_unavailable")
        finally:
            body.close()
        if (
            len(carrier) != intent.size_bytes
            or hashlib.sha256(carrier).hexdigest() != intent.sha256
        ):
            return PackageObservation(code="extension_custody_unavailable")
        _remaining(self.deadline)
        try:
            inspected = inspect_upload_package(bytes(raw_manifest), bytes(carrier))
        except ValueError as error:
            return PackageObservation(
                code="extension_secret"
                if str(error) == "extension_secret"
                else "extension_invalid_package"
            )
        _remaining(self.deadline)
        if before != fingerprint(manifest.fd):
            raise CustodyError("Manifest custody changed")
        return inspected

    def inspect_package(self, intent, version, manifest):
        inspected = self._inspect_package(intent, version, manifest)
        if type(inspected) is PackageObservation:
            return inspected
        return PackageObservation(
            summary={
                "manifest_digest": inspected.manifest_digest,
                "carrier_digest": inspected.carrier_digest,
                "inventory_digest": hashlib.sha256(
                    canonical_json([asdict(row) for row in inspected.files])
                ).hexdigest(),
                "order_digest": hashlib.sha256(
                    canonical_json(list(inspected.skill_order))
                ).hexdigest(),
                "file_count": len(inspected.files),
                "skill_count": len(inspected.skill_order),
                "scope": inspected.scope,
                "qualified_for_runtime": inspected.qualified_for_runtime,
            }
        )

    def qualify_package(self, intent, version, manifest):
        inspected = self._inspect_package(intent, version, manifest)
        if type(inspected) is PackageObservation:
            return QualificationObservation(code=inspected.code)
        actual = [asdict(row) for row in inspected.files]
        sizes = [row.size for row in inspected.files]
        files, order = project_instruction_inventory(
            inspected.manifest_json, sizes, inspected.carrier_digest
        )
        if files != actual or order != list(inspected.skill_order):
            raise CustodyError("Qualification projection changed")
        _remaining(self.deadline)
        return QualificationObservation(
            summary={
                "manifest_digest": inspected.manifest_digest,
                "carrier_digest": inspected.carrier_digest,
                "inventory_digest": hashlib.sha256(canonical_json(actual)).hexdigest(),
                "order_digest": hashlib.sha256(
                    canonical_json(list(inspected.skill_order))
                ).hexdigest(),
                "file_count": len(actual),
                "skill_count": len(order),
                "scope": QUALIFICATION_SCOPE,
                "qualified_for_runtime": False,
                "profile": "instruction-only-v1",
                "file_sizes": sizes,
            }
        )


class ExtensionCustody:
    def __init__(self, binding: ObjectStoreBinding):
        binding.validate()
        _qualified_sdk()
        self.binding, self.children = binding, SDKChildOwner()

    def close(self):
        return self.children.close()

    def inspect_package(self, intent, deadline, *, manifest, version):
        unavailable = PackageObservation(code="extension_custody_unavailable")
        try:
            validate_intent(intent)
            validate_version(version)
            end = deadline_end(deadline)
            if type(manifest) is not VerifiedSpool or not 1 <= manifest.bytes <= MANIFEST_BYTES:
                raise CustodyError("Invalid manifest custody")
            fingerprint(manifest.fd)
            if intent.size_bytes > CARRIER_BYTES:
                return PackageObservation(code="extension_invalid_package", local_quiescent=True)
        except (CustodyError, OSError):
            return replace(unavailable, local_quiescent=True)
        result = self.children.run(
            "ai_support.extensions.upload_custody",
            {
                "operation": "inspect",
                "binding": asdict(self.binding),
                "intent": asdict(intent),
                "deadline": deadline.isoformat(),
                "spool": asdict(manifest),
                "version": version,
            },
            end,
            (manifest.fd,),
        )
        observed = unavailable
        try:
            value = (
                strict_json(result.output, max_bytes=4096) if result.output is not None else None
            )
            if type(value) is dict and set(value) == {"summary", "code", "local_quiescent"}:
                candidate = PackageObservation(**value)
                if type(candidate.local_quiescent) is not bool:
                    raise ValueError("Invalid inspection observation")
                if candidate.summary is not None:
                    if candidate.code is not None or not check_summary(
                        candidate.summary, manifest.sha256, intent.sha256
                    ):
                        raise ValueError("Invalid inspection summary")
                elif candidate.code not in {
                    "extension_invalid_package",
                    "extension_secret",
                    "extension_custody_unavailable",
                }:
                    raise ValueError("Invalid inspection outcome")
                observed = candidate
        except (ValueError, TypeError, UnicodeError):
            pass
        return replace(observed, local_quiescent=result.local_quiescent)

    def qualify_package(self, intent, deadline, *, manifest, version):
        unavailable = QualificationObservation(code="extension_custody_unavailable")
        try:
            validate_intent(intent)
            validate_version(version)
            end = deadline_end(deadline, maximum=300)
            raw_manifest, before = read_manifest(manifest, end)
            if intent.size_bytes > CARRIER_BYTES:
                return QualificationObservation(
                    code="extension_invalid_package", local_quiescent=True
                )
        except (CustodyError, OSError):
            return replace(unavailable, local_quiescent=True)
        result = self.children.run(
            "ai_support.extensions.upload_custody",
            {
                "operation": "qualify",
                "binding": asdict(self.binding),
                "intent": asdict(intent),
                "deadline": deadline.isoformat(),
                "spool": asdict(manifest),
                "version": version,
            },
            end,
            (manifest.fd,),
        )
        # The child-provided flag is never physical proof. Preserve an unquiet
        # owner's hold without returning a success report to any consumer.
        if not result.local_quiescent:
            return unavailable
        observed = unavailable
        try:
            _remaining(end)
            if before != fingerprint(manifest.fd):
                raise CustodyError("Manifest custody changed")
            value = (
                strict_json(result.output, max_bytes=QUALIFICATION_RESPONSE_BYTES)
                if result.output is not None
                else None
            )
            if type(value) is not dict or set(value) != {"summary", "code", "local_quiescent"}:
                raise ValueError("Invalid qualification observation")
            if type(value["local_quiescent"]) is not bool:
                raise ValueError("Invalid qualification observation")
            compact = value["summary"]
            if compact is None:
                if value["code"] not in {
                    "extension_invalid_package",
                    "extension_secret",
                    "extension_custody_unavailable",
                }:
                    raise ValueError("Invalid qualification outcome")
                observed = QualificationObservation(code=value["code"])
            else:
                if (
                    value["code"] is not None
                    or type(compact) is not dict
                    or set(compact)
                    != {
                        "manifest_digest",
                        "carrier_digest",
                        "inventory_digest",
                        "order_digest",
                        "file_count",
                        "skill_count",
                        "scope",
                        "qualified_for_runtime",
                        "profile",
                        "file_sizes",
                    }
                ):
                    raise ValueError("Invalid qualification summary")
                files, order = project_instruction_inventory(
                    raw_manifest, compact["file_sizes"], intent.sha256
                )
                summary = {key: item for key, item in compact.items() if key != "file_sizes"}
                summary.update(files=files, skill_order=order)
                if not check_qualification_summary(summary, manifest.sha256, intent.sha256):
                    raise ValueError("Invalid qualification summary")
                _remaining(end)
                if before != fingerprint(manifest.fd):
                    raise CustodyError("Manifest custody changed")
                observed = QualificationObservation(summary=summary)
        except (CustodyError, OSError, ValueError, TypeError, UnicodeError, RecursionError):
            pass
        return replace(observed, local_quiescent=True)

    def run(self, operation, intent, deadline, *, spool=None, version=None):
        try:
            validate_intent(intent)
            end = deadline_end(deadline)
            if operation not in {"put", "verify", "delete"}:
                raise CustodyError("Invalid extension operation")
            if version is not None:
                validate_version(version)
            if operation == "put":
                if type(spool) is not VerifiedSpool:
                    raise CustodyError("Invalid extension spool")
                fingerprint(spool.fd)
        except (CustodyError, OSError):
            return Observation(sent=False if operation == "put" else None, local_quiescent=True)
        result = self.children.run(
            "ai_support.extensions.upload_custody",
            {
                "operation": operation,
                "binding": asdict(self.binding),
                "intent": asdict(intent),
                "deadline": deadline.isoformat(),
                "spool": asdict(spool) if spool else None,
                "version": version,
            },
            end,
            (spool.fd,) if spool else (),
        )
        observation = Observation()
        try:
            if result.output is not None and len(result.output) <= 4096:
                value = json.loads(result.output)
                candidate = Observation(**value)
                if any(
                    type(getattr(candidate, field)) is not bool
                    for field in ("verified", "absent", "local_quiescent")
                ):
                    raise ValueError("Invalid observation")
                if candidate.sent is not None and type(candidate.sent) is not bool:
                    raise ValueError("Invalid observation")
                if candidate.version is not None:
                    validate_version(candidate.version)
                observation = candidate
        except (ValueError, TypeError):
            pass
        return replace(observation, local_quiescent=result.local_quiescent)


def child():
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL, TRANSFER_SECONDS)
    logging.disable(logging.CRITICAL)
    raw = sys.stdin.buffer.read(32 * 1024 + 1)
    if len(raw) > 32 * 1024:
        return
    value = json.loads(raw)
    end = deadline_end(
        datetime.fromisoformat(value["deadline"]),
        maximum=300 if value["operation"] == "qualify" else TRANSFER_SECONDS,
    )
    signal.setitimer(signal.ITIMER_REAL, _remaining(end))
    binding = ObjectStoreBinding.from_mapping(value["binding"])
    intent = UploadIntent(**value["intent"])
    validate_intent(intent)
    sdk, result = None, Observation()
    try:
        sdk = Storage(binding, end)
        if value["operation"] == "put":
            result = sdk.put(intent, VerifiedSpool(**value["spool"]))
        elif value["operation"] == "verify":
            result = sdk.verify(intent, value["version"])
        elif value["operation"] == "delete":
            result = sdk.delete(intent, value["version"])
        elif value["operation"] == "inspect":
            result = sdk.inspect_package(intent, value["version"], VerifiedSpool(**value["spool"]))
        elif value["operation"] == "qualify":
            result = sdk.qualify_package(intent, value["version"], VerifiedSpool(**value["spool"]))
    except Exception:
        # No exception content crosses this private process boundary. SDK sent
        # counts include preflight reads: conservatively retain any uncertainty.
        if value["operation"] == "put" and sdk is not None and sdk.sent == 0:
            result = Observation(sent=False)
    finally:
        if sdk is not None:
            sdk.client.close()
    output = json.dumps(asdict(result), separators=(",", ":")).encode()
    if value["operation"] == "qualify" and len(output) > QUALIFICATION_RESPONSE_BYTES:
        return
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        child()
    except Exception:
        sys.exit(1)
