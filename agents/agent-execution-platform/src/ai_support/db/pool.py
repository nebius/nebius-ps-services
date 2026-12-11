"""One bounded runtime pool; migration credentials are never accepted."""

from contextlib import contextmanager, nullcontext

from psycopg.pq import TransactionStatus
from psycopg_pool import ConnectionPool

from ai_support.db.binding import check_identity, validate_binding, validate_connection


class DomainPool:
    def __init__(self, binding, url):
        self.binding = validate_binding(binding)
        validate_connection(self.binding, url, "runtime")
        self._pool = ConnectionPool(
            url,
            min_size=0,
            max_size=self.binding["pool_limit"],
            timeout=10,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": None},
        )

    def open(self):
        self._pool.open()
        with self.connection():
            pass

    def connection(self, timeout=None):
        return self._checked_connection(timeout, bounded=False)

    def _bounded_connection(self):
        """Fixed private admission transaction, including checkout identity SQL."""
        return self._checked_connection(10, bounded=True)

    @contextmanager
    def _checked_connection(self, timeout, *, bounded):
        with self._pool.connection(timeout=timeout) as connection:
            if bounded and connection.info.transaction_status != TransactionStatus.IDLE:
                raise ValueError("Private admission requires an idle connection")
            with connection.transaction() if bounded else nullcontext():
                if bounded:
                    # Fixed PostgreSQL 18 limits precede even identity validation.
                    # LOCAL settings and tenant scope expire with this transaction.
                    connection.execute("SET LOCAL lock_timeout='2s'")
                    connection.execute("SET LOCAL statement_timeout='5s'")
                    connection.execute("SET LOCAL idle_in_transaction_session_timeout='5s'")
                    connection.execute("SET LOCAL transaction_timeout='10s'")
                check_identity(connection, self.binding, "runtime")
                yield connection

    def close(self):
        self._pool.close()
