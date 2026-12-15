"""Concrete protected initial-Case SQL owner; no injectable authority or runner."""

from __future__ import annotations

import asyncio
import os
import re

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.pq import TransactionStatus
from psycopg_pool import AsyncConnectionPool, PoolTimeout, TooManyRequests

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.db.application_service_binding import validate_binding
from ai_support.deployment_control.inputs import protected_read
from ai_support.deployment_control.transport import peer_from_scope

REQUEST_BYTES = 4096
REQUEST_FIELDS = {
    "schema_version",
    "command_id",
    "workflow_binding_id",
    "transition_sequence",
    "decision_digest",
}
SQL = "SELECT aep.commit_initial_create(%s,%s,%s,%s,%s)"
PROLOGUE = (
    "BEGIN ISOLATION LEVEL READ COMMITTED",
    "SET LOCAL lock_timeout='2s'",
    "SET LOCAL statement_timeout='5s'",
    "SET LOCAL transaction_timeout='10s'",
    "SET LOCAL idle_in_transaction_session_timeout='5s'",
)
SQL_STATUS = {
    "P0400": 400,
    "P0422": 422,
    "P0413": 413,
    "P0401": 401,
    "P0403": 403,
    "P0404": 404,
    "P0409": 409,
    "P0503": 503,
    "57014": 503,
    "55P03": 503,
    "25P03": 503,
    "25P04": 503,
}


class InitialApplicationError(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__("Initial Case request unavailable")


def _text(value):
    return (
        type(value) is str
        and 1 <= len(value) <= 512
        and "\x00" not in value
        and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)
    )


def decode_request(raw):
    if type(raw) is not bytes:
        raise InitialApplicationError(400)
    if len(raw) > REQUEST_BYTES:
        raise InitialApplicationError(413)
    try:
        value = strict_json(raw, max_bytes=REQUEST_BYTES, max_nodes=16)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise InitialApplicationError(400) from None
    if (
        type(value) is not dict
        or set(value) != REQUEST_FIELDS
        or any(
            type(value[key]) is not int or value[key] != 1
            for key in ("schema_version", "transition_sequence")
        )
        or not all(_text(value[key]) for key in ("command_id", "workflow_binding_id"))
        or type(value["decision_digest"]) is not str
        or re.fullmatch("[a-f0-9]{64}", value["decision_digest"]) is None
    ):
        raise InitialApplicationError(422)
    return value


async def _drain(task):
    """Join actual custody despite repeated cancellation of its caller."""
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            continue
        except Exception:
            break
    if not task.cancelled():
        task.exception()


async def _join_cleanup(task):
    """Join one real cleanup operation, then propagate caller cancellation."""
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await _drain(task)
        raise


def _cancel(task):
    if not task.done() and not task.cancelling():
        task.cancel()


class InitialCaseApplication:
    """One pool for the fixed service identity, constructed from protected files.

    Startup composition owns these files and explicit deployment/environment.
    Request code cannot provide a connection, role, peer record or authorization.
    """

    def __init__(
        self, *, bindings_file, service_binding_file, connection_file, deployment_id, environment_id
    ):
        try:
            domains = strict_json(protected_read(bindings_file, 32768), max_bytes=32768)
            service = validate_binding(
                strict_json(protected_read(service_binding_file, 16384), max_bytes=16384),
                domains,
                deployment_id=deployment_id,
                environment_id=environment_id,
            )
            material = strict_json(protected_read(connection_file, 16384), max_bytes=16384)
            if (
                type(material) is not dict
                or set(material) != {"secret_ref", "conninfo"}
                or material["secret_ref"] != service["case_initial_writer_secret_ref"]
                or type(material["conninfo"]) is not str
                or any(key.startswith("PG") for key in os.environ)
            ):
                raise ValueError
            parameters = conninfo_to_dict(material["conninfo"])
            if (
                not set(parameters)
                <= {
                    "host",
                    "port",
                    "user",
                    "password",
                    "dbname",
                    "sslmode",
                    "sslrootcert",
                    "connect_timeout",
                }
                or parameters.get("user") != service["case_initial_writer_role"]
                or parameters.get("dbname") != "application_db"
                or not parameters.get("password")
                or not parameters.get("host")
                or "," in parameters["host"]
                or not re.fullmatch("[0-9]{1,5}", parameters.get("port", ""))
                or not 1 <= int(parameters["port"]) <= 65535
                or parameters.get("connect_timeout", "2") != "2"
                or parameters.get("sslmode")
                not in {None, "disable", "require", "verify-ca", "verify-full"}
            ):
                raise ValueError
            self._role = service["case_initial_writer_role"]
            self._registry = ContractRegistry()
            self._pool = AsyncConnectionPool(
                make_conninfo(**parameters),
                open=False,
                min_size=0,
                max_size=service["case_initial_writer_pool_limit"],
                max_waiting=16,
                timeout=2,
                reconnect_timeout=2,
                num_workers=1,
                name="case-initial-writer",
                kwargs={
                    "autocommit": True,
                    "prepare_threshold": None,
                    "connect_timeout": 2,
                    "application_name": "aep.case-initial-writer",
                    "options": "-c search_path=pg_catalog -c statement_timeout=5000 -c lock_timeout=2000 -c transaction_timeout=10000 -c idle_in_transaction_session_timeout=5000",
                },
            )
        except (ValueError, TypeError, KeyError, psycopg.Error, RecursionError):
            raise ValueError("Protected initial Case startup material required") from None
        self._active = set()
        self._opened = False
        self._closing = False
        self._shutdown = None

    async def _identity(self, connection):
        row = await (
            await connection.execute(
                "SELECT session_user,current_user,current_database(),rolcanlogin,rolsuper,rolbypassrls,"
                "rolcreatedb,rolcreaterole,rolinherit,rolreplication FROM pg_catalog.pg_roles WHERE rolname=current_user"
            )
        ).fetchone()
        if row != (
            self._role,
            self._role,
            "application_db",
            True,
            False,
            False,
            False,
            False,
            False,
            False,
        ):
            raise InitialApplicationError(503)
        row = await (
            await connection.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members WHERE member=pg_catalog.to_regrole(%s)),"
                "has_database_privilege(current_database(),'CREATE,TEMP'),has_schema_privilege('aep','CREATE'),"
                "EXISTS(SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='aep' AND c.relkind IN ('r','p','v','m','f') AND "
                "(has_table_privilege(c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') "
                "OR has_any_column_privilege(c.oid,'INSERT,UPDATE,REFERENCES'))),"
                "EXISTS(SELECT 1 FROM pg_catalog.pg_class WHERE relowner=pg_catalog.to_regrole(%s)),"
                "EXISTS(SELECT 1 FROM pg_catalog.pg_namespace WHERE nspowner=pg_catalog.to_regrole(%s)),"
                "EXISTS(SELECT 1 FROM pg_catalog.pg_proc WHERE proowner=pg_catalog.to_regrole(%s)),"
                "coalesce(has_function_privilege(to_regprocedure('aep.commit_initial_create(text,bytea,text,timestamptz,timestamptz)'),'EXECUTE'),false)",
                (self._role,) * 4,
            )
        ).fetchone()
        if row != (False,) * 7 + (True,):
            raise InitialApplicationError(503)

    async def open(self):
        if self._opened or self._closing:
            raise ValueError("Initial Case owner cannot reopen")
        connection = None
        try:
            await self._pool.open()
            connection = await self._pool.getconn(timeout=2)
            if connection.info.transaction_status != TransactionStatus.IDLE:
                raise ValueError
            await self._identity(connection)
            # Transfer custody once; cancellation after return must not return
            # the same lease again while disposing the startup pool.
            returned, connection = connection, None
            await _join_cleanup(asyncio.create_task(self._pool.putconn(returned)))
        except BaseException as error:
            self._closing = True
            self._shutdown = asyncio.create_task(self._failed_open(connection))
            await _join_cleanup(self._shutdown)
            if not isinstance(error, Exception):
                raise
            raise ValueError("Protected initial Case startup identity unavailable") from None
        self._opened = True

    async def _failed_open(self, connection):
        try:
            if connection is not None:
                try:
                    await connection.close()
                finally:
                    await self._pool.putconn(connection)
        finally:
            await self._close()

    async def close(self):
        self._closing = True
        if self._shutdown is None:
            self._shutdown = asyncio.create_task(self._close())
        await _join_cleanup(self._shutdown)

    async def _close(self):
        for task in tuple(self._active):
            _cancel(task)
        for task in tuple(self._active):
            await _drain(task)
        await self._pool.close(timeout=10)
        self._opened = False

    async def commit(self, *, scope, case_id, request_bytes):
        """Return the saved canonical receipt only after actual COMMIT acknowledgment."""
        if not self._opened or self._closing:
            raise InitialApplicationError(503)
        request = decode_request(request_bytes)
        if not _text(case_id):
            raise InitialApplicationError(422)
        try:
            peer = peer_from_scope(scope)
        except (ValueError, TypeError):
            raise InitialApplicationError(401) from None
        task = asyncio.create_task(self._execute(case_id, request_bytes, request, peer))
        self._active.add(task)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            _cancel(task)
            await _drain(task)
            raise
        finally:
            self._active.discard(task)

    async def _execute(self, case_id, raw, request, peer):
        connection = None
        committing = False
        try:
            connection = await self._pool.getconn(timeout=2)
            if connection.info.transaction_status != TransactionStatus.IDLE:
                await connection.close()
                raise InitialApplicationError(503)
            for statement in PROLOGUE:
                await connection.execute(statement)
            await self._identity(connection)
            row = await (
                await connection.execute(
                    SQL, (case_id, raw, peer.fingerprint, peer.not_before, peer.not_after)
                )
            ).fetchone()
            if row is None or len(row) != 1 or type(row[0]) not in (bytes, memoryview):
                raise InitialApplicationError(500)
            result = bytes(row[0])
            value = strict_json(result, max_bytes=4096, max_nodes=32)
            self._registry.validate("CommandReceipt", value)
            if (
                canonical_json(value) != result
                or value["case_id"] != case_id
                or value["command_id"] != request["command_id"]
                or value["workflow_binding_id"] != request["workflow_binding_id"]
                or value["status"] not in {"applied", "rejected", "expired"}
            ):
                raise InitialApplicationError(500)
            committing = True
            await connection.execute("COMMIT")
            return result
        except BaseException as error:
            if connection is not None:
                try:
                    if committing:
                        # A missing ACK is unknown. Discard; never retry or infer
                        # rollback from connection closure after COMMIT was sent.
                        await connection.close()
                    else:
                        await connection.rollback()
                except BaseException:
                    await connection.close()
            if isinstance(error, (asyncio.CancelledError, InitialApplicationError)):
                raise
            if isinstance(error, psycopg.Error):
                raise InitialApplicationError(
                    SQL_STATUS.get(
                        error.sqlstate, 503 if isinstance(error, psycopg.OperationalError) else 500
                    )
                ) from None
            if isinstance(error, (PoolTimeout, TooManyRequests, TimeoutError)):
                raise InitialApplicationError(503) from None
            if not isinstance(error, Exception):
                raise
            raise InitialApplicationError(500) from None
        finally:
            if connection is not None:
                # Returning a lease can await the pool lock. Keep that single
                # operation owned and joined even if disconnect arrives here.
                returned = asyncio.create_task(self._pool.putconn(connection))
                await _join_cleanup(returned)
