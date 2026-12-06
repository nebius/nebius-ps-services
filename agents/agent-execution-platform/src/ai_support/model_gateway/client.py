"""One fixed mutually authenticated control channel; no credentials in commands."""

from __future__ import annotations

import ssl
import time
from urllib.parse import urlsplit

import httpx

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.inputs import protected_read

from .catalog_contracts import catalog_command
from .contracts import GatewayError, command, digest, require, revision

_ROOT = "/internal/v1/model-gateway"
_LIMIT = 32 * 1024 * 1024


class GatewayClient:
    def __init__(self, *, origin, certificate_file, key_file, ca_file):
        parsed = urlsplit(origin)
        require(
            parsed.scheme == "https"
            and parsed.hostname
            and parsed.path in {"", "/"}
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
            and "\\" not in origin
        )
        self._origin = origin.rstrip("/")
        ca = protected_read(ca_file, 65536)
        certificate = protected_read(certificate_file, 65536)
        key = protected_read(key_file, 65536)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(cadata=ca.decode("ascii"))
        context.load_cert_chain(str(certificate_file), str(key_file))
        require(
            certificate == protected_read(certificate_file, 65536)
            and key == protected_read(key_file, 65536)
        )
        self._client = httpx.Client(
            verify=context,
            trust_env=False,
            follow_redirects=False,
            http2=False,
            timeout=httpx.Timeout(5.0, connect=5.0),
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
            headers={"accept": "application/json", "accept-encoding": "identity"},
        )

    def close(self):
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def request(self, action, raw):
        """No retry. Ambiguous replies reconcile the same immutable operation ID."""
        parsed = command(action, raw)
        if action == "boot":
            path = _ROOT + "/boot"
        elif action == "prepare":
            path = _ROOT + "/loads/prepare"
        else:
            require(action in {"acknowledge", "status", "inputs"})
            path = _ROOT + "/loads/" + parsed.record["load_id"] + "/" + action
        return self._request(path, parsed.canonical_bytes)

    def catalog(self, action, raw, *, registry):
        """One private catalog call. A lost dispatch reply never permits a send."""
        parsed = catalog_command(action, raw, registry)
        return self._request(_ROOT + "/catalog/" + action, canonical_json(parsed))

    def _request(self, path, raw):
        started = time.monotonic()
        try:
            with self._client.stream(
                "POST",
                self._origin + path,
                content=raw,
                headers={"content-type": "application/json"},
            ) as response:
                require(
                    response.status_code == 200
                    and response.headers.get("content-encoding", "identity") == "identity"
                    and response.headers.get("content-type", "").split(";")[0] == "application/json"
                )
                chunks, count = [], 0
                for chunk in response.iter_raw():
                    count += len(chunk)
                    require(count <= _LIMIT and time.monotonic() - started < 15)
                    chunks.append(chunk)
                require(time.monotonic() - started < 15)
            result = b"".join(chunks)
            require(result and canonical_json(strict_json(result, max_bytes=_LIMIT)) == result)
            return result
        except (httpx.HTTPError, ValueError, UnicodeError, RecursionError):
            raise GatewayError("Model gateway control response unavailable") from None

    def status(self, *, operation_id, load_id, designation_revision, boot_epoch, boot_id):
        raw = self.request(
            "status",
            canonical_json(
                {
                    "operation_id": operation_id,
                    "load_id": load_id,
                    "expected_designation_revision": designation_revision,
                    "boot_epoch": boot_epoch,
                    "boot_id": boot_id,
                }
            ),
        )
        value = strict_json(raw)
        require(
            type(value) is dict
            and set(value)
            == {
                "load_id",
                "configuration_digest",
                "state",
                "designation_revision",
                "boot_epoch",
                "boot_id",
            }
            and value["load_id"] == load_id
            and value["state"] in {"active", "pending", "superseded"}
            and value["designation_revision"] == designation_revision
            and value["boot_epoch"] == boot_epoch
            and value["boot_id"] == boot_id
        )
        digest(value["configuration_digest"])
        revision(value["designation_revision"])
        revision(value["boot_epoch"])
        return value
