"""Mandatory-mTLS initial, message and loader routes with one command pool."""

from __future__ import annotations

import asyncio

from ai_support.deployment_control.transport import peer_from_scope, private_config

from .command_control import CaseCommandControl
from .command_loader_app import PATH as LOADER_PATH
from .command_loader_app import CommandLoaderASGIApplication
from .initial_application import _join_cleanup
from .initial_application_app import InitialCaseASGIApplication, _response
from .message_application_app import PATH, MessageCaseASGIApplication


class PrivateCaseASGIApplication:
    """Startup owns each declared service pool; handlers cannot supply connections."""

    def __init__(
        self,
        *,
        bindings_file,
        service_binding_file,
        initial_connection_file,
        command_connection_file,
        deployment_id,
        environment_id,
    ):
        common = {
            "bindings_file": bindings_file,
            "service_binding_file": service_binding_file,
            "deployment_id": deployment_id,
            "environment_id": environment_id,
        }
        self._initial = InitialCaseASGIApplication(
            **common, connection_file=initial_connection_file
        )
        self._command_control = CaseCommandControl(
            **common, connection_file=command_connection_file
        )
        self._message = MessageCaseASGIApplication(self._command_control)
        self._loader = CommandLoaderASGIApplication(self._command_control)
        self._closing = False
        self._opened = False
        self._shutdown = None

    async def open(self):
        if self._opened or self._closing:
            raise ValueError("Private Case application cannot reopen")
        try:
            await self._initial.open()
            await self._command_control.open()
        except BaseException:
            await self.close()
            raise
        self._opened = True

    async def close(self):
        self._closing = True
        if self._shutdown is None:
            self._shutdown = asyncio.create_task(self._close())
        await _join_cleanup(self._shutdown)

    async def _close(self):
        # Stop both admissions promptly and join both independent owners even
        # when one cleanup fails. Caller cancellation cannot abandon either.
        results = await asyncio.gather(
            self._initial.close(), self._command_control.close(), return_exceptions=True
        )
        self._opened = False
        for result in results:
            if isinstance(result, BaseException):
                raise result

    def private_config(self, *, host, port, certificate_file, key_file, ca_file):
        return private_config(
            self,
            host=host,
            port=port,
            certificate_file=certificate_file,
            key_file=key_file,
            ca_file=ca_file,
        )

    async def __call__(self, scope, receive, send):
        if self._closing:
            try:
                if scope.get("type") != "http" or scope.get("scheme") != "https":
                    raise ValueError
                peer_from_scope(scope)
            except (ValueError, TypeError):
                return await _response(send, 401)
            return await _response(send, 503)
        path = scope.get("path")
        if type(path) is str and PATH.fullmatch(path):
            return await self._message(scope, receive, send)
        if type(path) is str and LOADER_PATH.fullmatch(path):
            return await self._loader(scope, receive, send)
        # The initial application retains its exact initial-only path parser.
        return await self._initial(scope, receive, send)
