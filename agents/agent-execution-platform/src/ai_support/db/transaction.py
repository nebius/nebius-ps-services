"""Transaction-local authority survives nested savepoints and always rolls back."""

from contextlib import contextmanager


@contextmanager
def tenant_transaction(connection, *, tenant_id, principal_id, application_project_id=None):
    # Only an omitted project selects tenant scope. Reject invalid identities
    # before starting a transaction or comparing against a nested scope.
    supplied = (tenant_id, principal_id)
    if application_project_id is not None:
        supplied += (application_project_id,)
    if any(type(value) is not str or not value or "\x00" in value for value in supplied):
        raise ValueError("Invalid transaction identity")
    requested = (
        tenant_id,
        principal_id,
        "" if application_project_id is None else application_project_id,
    )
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
