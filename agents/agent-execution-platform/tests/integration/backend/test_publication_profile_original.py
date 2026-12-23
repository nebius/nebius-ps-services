"""Actual PostgreSQL constraint mechanics on an explicitly synthetic small table.

This does not establish the complete successor catalog, genuine enrollment,
publication authority or installation. The separate registration owner must
qualify those catalogs and ledgers against accepted current originals.
"""

import json
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from tests.fixtures.foundation import DatabaseFixture, docker

from ai_support.deployment_control import publication_profile_migration as migration

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    resource = DatabaseFixture(migrate_schemas=False)
    try:
        with resource:
            print(
                json.dumps(
                    dict(
                        kind="publication_constraint_fixture",
                        owner=resource.owner,
                        container_id=resource.container_id,
                        directory=str(resource.directory),
                        image_id=resource.identity["image_id"],
                        synthetic_prerequisite=True,
                    )
                )
            )
            yield resource
    finally:
        result = docker(
            "container",
            "ls",
            "--all",
            "--no-trunc",
            "--filter",
            "label=aep.foundation.owner=" + resource.owner,
            "--format",
            "{{.ID}}",
        )
        assert not result.stdout.strip()
        assert resource.temporary is None or not Path(resource.temporary.name).exists()
        print(
            json.dumps(
                dict(
                    kind="publication_constraint_cleanup",
                    owner=resource.owner,
                    containers_absent=True,
                    directory_absent=True,
                )
            )
        )


@contextmanager
def table(database, *, constraint=migration.PREDECESSOR):
    with database.connect() as connection:
        try:
            connection.execute("CREATE SCHEMA IF NOT EXISTS aep")
            connection.execute(
                "CREATE TABLE aep.project_model_operations (identity integer PRIMARY KEY,kind text NOT NULL,"
                "CONSTRAINT project_model_operations_kind_check " + constraint + ")"
            )
            connection.execute(
                "INSERT INTO aep.project_model_operations VALUES(1,'validate'),(2,'probe'),(3,'disable')"
            )
            yield connection
        finally:
            connection.rollback()


def rows(connection):
    return connection.execute(
        "SELECT * FROM aep.project_model_operations ORDER BY identity"
    ).fetchall()


def test_actual_constraint_preserves_rows_and_replay_has_no_catalog_change(database):
    with table(database) as connection:
        before = rows(connection)
        assert migration._constraint(connection) == migration.PREDECESSOR
        migration.migrate_publication_profile_constraint(connection, "runtime")
        assert rows(connection) == before
        assert migration._constraint(connection) == migration.SUCCESSOR
        connection.execute("INSERT INTO aep.project_model_operations VALUES(4,'activate')")
        oid = connection.execute(
            "SELECT oid FROM pg_constraint WHERE conname='project_model_operations_kind_check'"
        ).fetchall()
        migration.migrate_publication_profile_constraint(connection, "runtime")
        assert (
            connection.execute(
                "SELECT oid FROM pg_constraint WHERE conname='project_model_operations_kind_check'"
            ).fetchall()
            == oid
        )
        assert rows(connection) == [*before, (4, "activate")]


def test_actual_savepoint_rollback_restores_old_constraint_and_rows(database):
    with table(database) as connection:
        before = rows(connection)
        with pytest.raises(RuntimeError, match="declared rollback"), connection.transaction():
            migration.migrate_publication_profile_constraint(connection, "runtime")
            connection.execute("INSERT INTO aep.project_model_operations VALUES(4,'activate')")
            raise RuntimeError("declared rollback")
        assert migration._constraint(connection) == migration.PREDECESSOR
        assert rows(connection) == before
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute("INSERT INTO aep.project_model_operations VALUES(4,'activate')")


def test_actual_unknown_kind_remains_forbidden(database):
    with table(database) as connection:
        migration.migrate_publication_profile_constraint(connection, "runtime")
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute("INSERT INTO aep.project_model_operations VALUES(4,'arbitrary')")


def test_actual_drifted_predecessor_is_not_repaired(database):
    drift = "CHECK (kind IN ('validate','probe','disable','arbitrary'))"
    with table(database, constraint=drift) as connection:
        before = migration._constraint(connection), rows(connection)
        with pytest.raises(ValueError, match="publication_profile_constraint_rejected"):
            migration.migrate_publication_profile_constraint(connection, "runtime")
        assert (migration._constraint(connection), rows(connection)) == before


def test_supplied_connection_projection_never_opens_sql():
    with pytest.raises(ValueError, match="publication_profile_constraint_rejected"):
        migration.migrate_publication_profile_constraint(object(), "runtime")
