"""One bounded runtime pool; migration credentials are never accepted."""

from contextlib import contextmanager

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

    @contextmanager
    def connection(self, timeout=None):
        with self._pool.connection(timeout=timeout) as connection:
            check_identity(connection, self.binding, "runtime")
            yield connection

    def close(self):
        self._pool.close()
