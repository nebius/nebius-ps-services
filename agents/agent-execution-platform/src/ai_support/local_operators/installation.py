"""Transaction-local platform primitives shared by component and original owners.

These helpers confer no installation authority and never open a connection.
The caller owns the transaction, role checks and decision to create.
"""

from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json

from .inputs import require


def lock_platform(connection, key):
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        (canonical_json(["aep.local", *key]).decode(),),
    )


def read_platform(connection, key, *, for_update=False, generation_only=False):
    projection = "recovery_generation" if generation_only else "*"
    statement = (
        "SELECT "
        + projection
        + " FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s"
    )
    if for_update:
        statement += " FOR UPDATE"
    return connection.execute(statement, key).fetchone()


def insert_platform(connection, key, generation, *, origin):
    connection.execute(
        "INSERT INTO aep.local_platforms(deployment_id,environment_id,recovery_generation,head_sha256,original_installation) VALUES(%s,%s,%s,%s,%s)",
        (*key, generation, "0" * 64, Jsonb(origin)),
    )


def require_mutable(connection, key):
    """Separate projection preserves historical runtime grants and migration inputs."""
    row = connection.execute(
        "SELECT mutation_seal FROM aep.local_platforms WHERE deployment_id=%s "
        "AND environment_id=%s FOR UPDATE",
        key,
    ).fetchone()
    require(row is not None and row["mutation_seal"] is None)


def read_journal_pin(connection, key, generation):
    return connection.execute(
        "SELECT record FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s AND recovery_generation=%s",
        (*key, generation),
    ).fetchone()


def insert_journal_pin(connection, key, generation, record, *, component=False):
    statement = "INSERT INTO aep.local_journal_pins(deployment_id,environment_id,recovery_generation,record) VALUES(%s,%s,%s,%s)"
    if component:
        statement += " ON CONFLICT DO NOTHING"
    connection.execute(statement, (*key, generation, Jsonb(record)))
