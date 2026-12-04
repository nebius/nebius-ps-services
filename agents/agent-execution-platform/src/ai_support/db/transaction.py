"""Transaction-local authority survives nested savepoints and always rolls back."""

from contextlib import contextmanager


@contextmanager
def tenant_transaction(connection, *, tenant_id, principal_id, application_project_id=None):
    if (
        not isinstance(tenant_id, str)
        or not tenant_id
        or not isinstance(principal_id, str)
        or not principal_id
    ):
        raise ValueError("Explicit tenant and principal required")
    requested = (tenant_id, principal_id, application_project_id or "")
    with connection.transaction():
        current = connection.execute(
            "SELECT current_setting('aep.tenant_id', true), current_setting('aep.principal_id', true), current_setting('aep.project_id', true)"
        ).fetchone()
        if any(current):
            if tuple(v or "" for v in current) != requested:
                raise ValueError("Nested authority cannot change")
        else:
            for key, value in zip(
                ("aep.tenant_id", "aep.principal_id", "aep.project_id"), requested, strict=True
            ):
                connection.execute("SELECT set_config(%s, %s, true)", (key, value))
        yield connection
