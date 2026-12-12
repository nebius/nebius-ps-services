"""Private bounded, one-send SDK primitives shared by custody and local journals.

Domain record validation, authorization and remote-writer settlement remain with
each facade. This module does not create a service or accept arbitrary commands.
"""

from __future__ import annotations

import json
import os
import re
import ssl
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

SDK_CONNECT_SECONDS = 5
SDK_READ_SECONDS = 30

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_METADATA_BYTES = 64 * 1024
_QUALIFIED_SDK_VERSION = "1.44.18"


def _qualified_sdk() -> None:
    import boto3  # type: ignore[import-untyped]
    import botocore  # type: ignore[import-untyped]

    if (
        boto3.__version__ != _QUALIFIED_SDK_VERSION
        or botocore.__version__ != _QUALIFIED_SDK_VERSION
    ):
        raise CustodyError("Unqualified custody SDK version")


class CustodyError(ValueError):
    """Static diagnostics only: never include endpoint, credentials or content."""


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ObjectStoreBinding:
    storage_binding_id: str
    endpoint_url: str
    region: str
    bucket: str
    namespace: str
    access_key_id: str
    secret_access_key: str
    session_token: str | None = None
    ca_bundle: str | None = None

    @classmethod
    def from_mapping(cls, value: object) -> ObjectStoreBinding:
        required = {
            "storage_binding_id",
            "endpoint_url",
            "region",
            "bucket",
            "namespace",
            "access_key_id",
            "secret_access_key",
        }
        if (
            type(value) is not dict
            or not required <= value.keys()
            or value.keys() - (required | {"session_token", "ca_bundle"})
        ):
            raise CustodyError("Invalid object-store binding")
        result = cls(**value)
        result.validate()
        return result

    def validate(self) -> None:
        for name, bound in (
            ("storage_binding_id", 128),
            ("region", 64),
            ("bucket", 63),
            ("namespace", 256),
            ("endpoint_url", 2048),
            ("access_key_id", 256),
            ("secret_access_key", 4096),
        ):
            item = getattr(self, name)
            if (
                type(item) is not str
                or not 0 < len(item) <= bound
                or any(ord(c) < 33 or ord(c) > 126 for c in item)
            ):
                raise CustodyError("Invalid object-store binding")
        if (
            not _NAME.fullmatch(self.storage_binding_id)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", self.region)
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", self.bucket)
        ):
            raise CustodyError("Invalid object-store binding")
        if ".." in self.bucket or not all(_NAME.fullmatch(x) for x in self.namespace.split("/")):
            raise CustodyError("Invalid object-store namespace")
        try:
            endpoint = urlsplit(self.endpoint_url)
            port = endpoint.port
        except ValueError:
            raise CustodyError("Invalid object-store endpoint") from None
        if (
            endpoint.scheme not in {"http", "https"}
            or not endpoint.hostname
            or endpoint.username is not None
            or endpoint.password is not None
            or endpoint.path
            or endpoint.query
            or endpoint.fragment
            or (port is not None and not 1 <= port <= 65535)
            or (endpoint.scheme == "http" and endpoint.hostname not in {"127.0.0.1", "::1"})
            or "%" in self.endpoint_url
            or "\\" in self.endpoint_url
        ):
            raise CustodyError("Invalid object-store endpoint")
        if self.session_token is not None and (
            type(self.session_token) is not str
            or not 1 <= len(self.session_token) <= 8192
            or any(ord(c) < 33 or ord(c) > 126 for c in self.session_token)
        ):
            raise CustodyError("Invalid object-store credential")
        if self.ca_bundle is not None:
            try:
                info = os.lstat(self.ca_bundle)
            except (OSError, TypeError):
                raise CustodyError("Invalid object-store CA file") from None
            if (
                not os.path.isabs(self.ca_bundle)
                or not stat.S_ISREG(info.st_mode)
                or info.st_mode & 0o022
            ):
                raise CustodyError("Invalid object-store CA file")


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise CustodyError("Custody deadline exceeded")
    return remaining


def _bound_metadata(session) -> None:
    """Guard the pinned SDK's eager body read, on this client's instance only.

    Botocore has no pre-buffer body-size event. Its URLLib3Session.send checks
    stream_output before filling AWSResponse._content. Keep that SDK transport,
    defer this eager read, and fill the same cache with a bounded body instead.
    Successful file GETs retain the normal StreamingBody path.
    """
    sdk_send = session.send

    def send(request):
        streaming = request.stream_output
        request.stream_output = True
        try:
            response = sdk_send(request)
        finally:
            request.stream_output = streaming
        if streaming and response.status_code < 300:
            return response
        try:
            declared = response.headers.get("content-length")
            if (
                request.method != "HEAD"
                and declared is not None
                and (
                    not declared.isascii()
                    or not declared.isdigit()
                    or int(declared) > _METADATA_BYTES
                )
            ):
                raise CustodyError("Custody metadata response exceeded bound")
            data = bytearray()
            while len(data) <= _METADATA_BYTES:
                chunk = response.raw.read(
                    min(8192, _METADATA_BYTES + 1 - len(data)), decode_content=False
                )
                if not chunk:
                    break
                data.extend(chunk)
            if len(data) > _METADATA_BYTES:
                raise CustodyError("Custody metadata response exceeded bound")
            response._content = bytes(data)
            return response
        finally:
            response.raw.close()

    session.send = send


class S3IO:
    """One process-local SDK client; the public owner bounds the whole process."""

    def __init__(self, binding: ObjectStoreBinding, deadline: float):
        import boto3
        import botocore.session  # type: ignore[import-untyped]
        from botocore.config import Config  # type: ignore[import-untyped]

        _qualified_sdk()
        self.binding, self.deadline, self.sent = binding, deadline, 0
        session = botocore.session.Session()
        session.set_config_variable("config_file", os.devnull)
        session.set_config_variable("credentials_file", os.devnull)
        session.set_config_variable("defaults_mode", "standard")
        session.set_config_variable("profile", None)
        session.set_credentials(
            binding.access_key_id, binding.secret_access_key, binding.session_token
        )
        client_session = boto3.session.Session(botocore_session=session)
        self.client = client_session.client(
            "s3",
            endpoint_url=binding.endpoint_url,
            region_name=binding.region,
            verify=binding.ca_bundle or True,
            config=Config(
                signature_version="s3v4",
                connect_timeout=min(SDK_CONNECT_SECONDS, _remaining(deadline)),
                read_timeout=min(SDK_READ_SECONDS, _remaining(deadline)),
                retries={"total_max_attempts": 1, "mode": "standard"},
                proxies={},
                s3={"addressing_style": "path", "use_accelerate_endpoint": False},
                inject_host_prefix=False,
                use_dualstack_endpoint=False,
                use_fips_endpoint=False,
                ignore_configured_endpoint_urls=True,
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        self.client.meta.events.register_first("before-send.s3", self._before_send)
        self.client.meta.events.register_first("needs-retry.s3", self._no_redirect)
        _bound_metadata(self.client._endpoint.http_session)

    def _bind_anonymous_ca(self, ca: bytes) -> None:
        """Bind exact trust bytes before any pool exists, without a reusable CA path."""
        transport = self.client._endpoint.http_session
        manager = transport._manager
        context = manager.connection_pool_kw.get("ssl_context")
        if (
            type(ca) is not bytes
            or not 0 < len(ca) <= 1_048_576
            or b"PRIVATE KEY" in ca
            or self.binding.ca_bundle is not None
            or not self.binding.endpoint_url.startswith("https://")
            or transport._verify is not True
            or self.sent != 0
            or len(manager.pools) != 0
            or type(context) is not ssl.SSLContext
            or context.verify_mode != ssl.CERT_REQUIRED
            or context.cert_store_stats()["x509"] != 0
        ):
            raise CustodyError("Custody CA binding rejected")
        try:
            context.load_verify_locations(cadata=ca.decode("ascii"))
            if context.cert_store_stats()["x509_ca"] == 0:
                raise ValueError
        except (ValueError, UnicodeError, ssl.SSLError):
            raise CustodyError("Custody CA binding rejected") from None

        def setup(conn, url, verify):
            # Pinned botocore otherwise assigns a cafile on every request. Keep
            # its context/options and urllib3 hostname checks, with only the
            # verified in-memory trust store and no default-root loading path.
            if (
                verify is not True
                or urlsplit(url).scheme != "https"
                or conn.conn_kw.get("ssl_context") is not context
                or conn.ca_certs is not None
                or conn.ca_cert_dir is not None
                or conn.conn_kw.get("ca_cert_data") is not None
                or conn.assert_hostname is not None
                or conn.assert_fingerprint is not None
            ):
                raise CustodyError("Custody CA transport rejected")
            conn.cert_reqs = "CERT_REQUIRED"

        transport._setup_ssl_cert = setup

    def _before_send(self, request, **kwargs):
        _remaining(self.deadline)
        self.sent += 1
        target, bound = urlsplit(request.url), urlsplit(self.binding.endpoint_url)
        if (
            self.sent != 1
            or (target.scheme, target.netloc) != (bound.scheme, bound.netloc)
            or target.path != self.path
        ):
            raise CustodyError("Custody redirect or resend refused")

    @staticmethod
    def _no_redirect(response=None, **kwargs):
        if response is not None and (
            300 <= response[0].status_code < 400
            or response[1].get("Error", {}).get("Code")
            in {
                "PermanentRedirect",
                "AuthorizationHeaderMalformed",
                "IllegalLocationConstraintException",
            }
            or (response[0].status_code == 400 and "x-amz-bucket-region" in response[0].headers)
        ):
            raise CustodyError("Custody redirect refused")

    def call(self, method, **kwargs):
        _remaining(self.deadline)
        self.sent = 0
        self.path = "/" + self.binding.bucket + ("/" + kwargs["Key"] if "Key" in kwargs else "")
        return getattr(self.client, method)(Bucket=self.binding.bucket, **kwargs)


@dataclass(frozen=True, slots=True)
class ChildResult:
    output: bytes | None
    local_quiescent: bool


class SDKChildOwner:
    """Only exact locally spawned children belong to this finite adapter owner."""

    def __init__(self):
        self._unreaped: set[subprocess.Popen] = set()

    @staticmethod
    def _reap(child: subprocess.Popen) -> bool:
        if child.poll() is not None:
            return True
        try:
            child.kill()
            child.wait(timeout=5)
            return True
        except (OSError, subprocess.TimeoutExpired):
            return child.poll() is not None

    def close(self) -> bool:
        for child in tuple(self._unreaped):
            if self._reap(child):
                self._unreaped.remove(child)
        return not self._unreaped

    def run(
        self,
        module: str,
        payload: dict,
        end: float,
        fds: tuple[int, ...] = (),
        *,
        cancel_event: threading.Event | None = None,
    ) -> ChildResult:
        if module not in {
            "ai_support.cloud_workspaces.custody",
            "ai_support.extensions.upload_custody",
            "ai_support.local_operators.journal_storage",
        }:
            raise CustodyError("Invalid custody child")
        if cancel_event is not None and type(cancel_event) is not threading.Event:
            raise CustodyError("Invalid custody cancellation")
        if cancel_event is not None and cancel_event.is_set():
            return ChildResult(None, True)
        data = json.dumps(payload, separators=(",", ":")).encode()
        control_limit = (
            64 * 1024 if module == "ai_support.local_operators.journal_storage" else 32 * 1024
        )
        if len(data) > control_limit:
            return ChildResult(None, True)
        child = None
        output = None
        try:
            _remaining(end)
            if cancel_event is not None and cancel_event.is_set():
                raise CustodyError("Custody cancelled")
            child = subprocess.Popen(
                [sys.executable, "-I", "-B", "-m", module],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=os.path.abspath(os.sep),
                close_fds=True,
                pass_fds=fds,
                env={"PATH": os.defpath, "AWS_EC2_METADATA_DISABLED": "true"},
            )
            if cancel_event is None:
                observed, _ = child.communicate(data, timeout=_remaining(end))
            else:
                pending = data
                while True:
                    if cancel_event.is_set():
                        raise CustodyError("Custody cancelled")
                    try:
                        observed, _ = child.communicate(pending, timeout=min(0.1, _remaining(end)))
                        break
                    except subprocess.TimeoutExpired:
                        # communicate retains pending input and partial output internally.
                        pending = None
            if child.returncode == 0 and len(observed) <= 32 * 1024:
                output = observed
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
            pass
        finally:
            quiescent = child is None or self._reap(child)
            if child is not None:
                if not quiescent:
                    self._unreaped.add(child)
                for stream in (child.stdin, child.stdout):
                    if stream is not None:
                        stream.close()
        if cancel_event is not None and (cancel_event.is_set() or time.monotonic() >= end):
            output = None
        return ChildResult(output, quiescent)
