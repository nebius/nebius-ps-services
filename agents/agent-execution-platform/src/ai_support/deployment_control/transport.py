"""Private Uvicorn 0.54.0 H11 adapter; real verified TLS peer evidence only."""

from __future__ import annotations

import logging
import ssl
from dataclasses import dataclass

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from .inputs import Leaf, leaf, protected_read

_SCOPE_KEY = object()
_PROVENANCE = object()


@dataclass(frozen=True, slots=True, repr=False)
class _Peer:
    leaf: Leaf
    provenance: object

    def __repr__(self):
        return "<VerifiedLifecyclePeer>"


def peer_from_scope(scope):
    peer = scope.get(_SCOPE_KEY)
    if type(peer) is not _Peer or peer.provenance is not _PROVENANCE:
        raise ValueError("Verified lifecycle transport required")
    return peer.leaf


class LifecycleH11Protocol(H11Protocol):
    def __init__(self, config, server_state, app_state, _loop=None):
        super().__init__(config, server_state, app_state, _loop)
        if (
            uvicorn.__version__ != "0.54.0"
            or config.http is not LifecycleH11Protocol
            or config.ssl is None
            or config.ssl.verify_mode != ssl.CERT_REQUIRED
            or not config.ssl_ca_certs
            or config.proxy_headers
            or config.ws != "none"
            or config.interface != "asgi3"
            or config.log_level != "warning"
            or config.access_log
            or logging.getLogger("uvicorn.asgi").isEnabledFor(5)
        ):
            raise ValueError("Unqualified lifecycle listener configuration")

    def connection_made(self, transport):
        super().connection_made(transport)
        try:
            peer_ssl = transport.get_extra_info("ssl_object")
            if not isinstance(peer_ssl, (ssl.SSLObject, ssl.SSLSocket)):
                raise ValueError("Verified TLS required")
            if (
                peer_ssl.context is not self.config.ssl
                or peer_ssl.context.verify_mode != ssl.CERT_REQUIRED
            ):
                raise ValueError("Verified TLS required")
            evidence = _Peer(leaf(peer_ssl.getpeercert(binary_form=True)), _PROVENANCE)
        except (ValueError, ssl.SSLError):
            self.app = _deny
            transport.close()
            return
        application = self.app

        async def connection_application(scope, receive, send):
            if scope.get("type") != "http" or scope.get("scheme") != "https":
                return await _deny(scope, receive, send)
            scoped = dict(scope)
            scoped[_SCOPE_KEY] = evidence
            await application(scoped, receive, send)

        # Never mutate shared config.loaded_app or retain DER in an ASGI scope.
        self.app = connection_application


async def _deny(scope, receive, send):
    await send({"type": "http.response.start", "status": 403, "headers": []})
    await send({"type": "http.response.body", "body": b""})


def private_config(application, *, host, port, certificate_file, key_file, ca_file):
    """Explicit protected server credentials and CA only; no ambient trust or public mount."""
    if uvicorn.__version__ != "0.54.0":
        raise ValueError("Unqualified lifecycle server version")
    for path in (certificate_file, key_file, ca_file):
        protected_read(path, 65536)
    config = uvicorn.Config(
        application,
        host=host,
        port=port,
        http=LifecycleH11Protocol,
        ws="none",
        interface="asgi3",
        proxy_headers=False,
        forwarded_allow_ips="",
        lifespan="off",
        log_level="warning",
        access_log=False,
        ssl_certfile=str(certificate_file),
        ssl_keyfile=str(key_file),
        ssl_ca_certs=str(ca_file),
        ssl_cert_reqs=ssl.CERT_REQUIRED,
        ssl_version=ssl.PROTOCOL_TLS_SERVER,
        timeout_keep_alive=5,
        timeout_graceful_shutdown=10,
        limit_concurrency=16,
        h11_max_incomplete_event_size=16384,
    )
    config.load()
    config.ssl.minimum_version = ssl.TLSVersion.TLSv1_2
    return config
