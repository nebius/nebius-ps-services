"""Command-loader endpoint shares the protected service owner and creates no pool."""

from __future__ import annotations

import asyncio
import re

from ai_support.deployment_control.transport import peer_from_scope

from .command_control import CaseCommandControl
from .initial_application import InitialApplicationError, _cancel, _drain
from .initial_application_app import REQUEST_SECONDS, _body, _headers, _response
from .message_application_records import MessageApplicationError

PATH = re.compile(r"/internal/v1/cases/([A-Za-z0-9._~-]{1,512})/commands/load")


class CommandLoaderASGIApplication:
    """Only the concrete protected owner is accepted at startup."""

    def __init__(self, owner):
        if type(owner) is not CaseCommandControl:
            raise TypeError("Protected Case command-control owner required")
        self._owner = owner

    async def __call__(self, scope, receive, send):
        owner = disconnected = None
        try:
            if scope.get("type") != "http" or scope.get("scheme") != "https":
                raise InitialApplicationError(401)
            try:
                peer_from_scope(scope)
            except (ValueError, TypeError):
                raise InitialApplicationError(401) from None
            path = scope.get("path")
            if (
                type(path) is not str
                or not PATH.fullmatch(path)
                or scope.get("raw_path") != path.encode("ascii")
                or scope.get("query_string", b"")
            ):
                raise InitialApplicationError(404)
            if scope.get("method") != "POST":
                raise InitialApplicationError(405)
            length = _headers(scope)
            raw = await _body(receive, length)
            case_id = PATH.fullmatch(path).group(1)
            owner = asyncio.create_task(
                self._owner.load_commands(scope=scope, case_id=case_id, request_bytes=raw)
            )
            disconnected = asyncio.create_task(receive())
            done, _ = await asyncio.wait(
                {owner, disconnected}, timeout=REQUEST_SECONDS, return_when=asyncio.FIRST_COMPLETED
            )
            if disconnected in done:
                _cancel(owner)
                await _drain(owner)
                return
            if owner not in done:
                _cancel(owner)
                await _drain(owner)
                raise InitialApplicationError(503)
            return await _response(send, 200, owner.result())
        except asyncio.CancelledError:
            if owner is not None:
                _cancel(owner)
                await _drain(owner)
            raise
        except (InitialApplicationError, MessageApplicationError) as error:
            return await _response(send, error.status)
        except TimeoutError:
            return await _response(send, 400)
        except Exception:
            return await _response(send, 500)
        finally:
            for task in (owner, disconnected):
                if task is not None:
                    _cancel(task)
                    await _drain(task)
