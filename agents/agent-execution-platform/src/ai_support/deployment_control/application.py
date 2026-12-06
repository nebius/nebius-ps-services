"""Fixed private control composition; no listener or public-API mounting.

The existing protected process constructs the two concrete owners and supplies
this application to transport.private_config. A registered role is checked by
each operation's actual owner; route selection never creates that authority.
"""

from ai_support.model_gateway.app import GatewayApplication
from ai_support.model_gateway.contracts import require
from ai_support.model_gateway.registry import GatewayControl

from .transport import peer_from_scope


class DeploymentControlApplication:
    def __init__(self, *, gateway, qualification):
        require(type(gateway) is GatewayControl)
        # These are explicit fixed dependencies. An unavailable producer is not
        # replaced with a callback, alternate route, fake control or public mount.
        from .configuration_model_control import ModelQualificationControl
        from .qualification_app import QualificationApplication

        require(type(qualification) is ModelQualificationControl)
        self._gateway = GatewayApplication(gateway)
        self._qualification = QualificationApplication(qualification)

    async def __call__(self, scope, receive, send):
        try:
            require(scope.get("type") == "http" and scope.get("scheme") == "https")
            peer_from_scope(scope)
            require(scope.get("method") == "POST" and not scope.get("query_string", b""))
            path = scope.get("path")
            require(type(path) is str and scope.get("raw_path") == path.encode("ascii"))
            if path == "/internal/v1/model-qualification/execute":
                target = self._qualification
            elif path.startswith("/internal/v1/model-gateway/"):
                # GatewayApplication remains the sole closed gateway route parser;
                # unknown paths are refused before body read or control access.
                target = self._gateway
            else:
                raise ValueError("Unknown protected control operation")
        except (ValueError, TypeError, UnicodeError):
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"cache-control", b"no-store"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": b""})
            return
        await target(scope, receive, send)
