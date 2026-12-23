"""Current M72 installation projections reject obsolete targets before SQL."""

import copy
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus
from tests.fixtures.installation_schema import synthetic_projection

from ai_support.db.installation_schema import RLS_TABLES, verify_schema
from ai_support.model_defaults_migration import TABLES


@pytest.mark.parametrize(
    "field,value",
    [
        ("target_version", 63),
        ("target_version", 64),
        ("target_version", 66),
        ("target_version", 67),
        ("target_version", 68),
        ("target_version", 69),
        ("target_version", 70),
        ("target_version", 71),
        ("target_version", True),
        ("postconditions_version", 13),
        ("postconditions_version", 14),
        ("postconditions_version", 16),
        ("postconditions_version", 17),
        ("postconditions_version", 18),
        ("postconditions_version", 19),
        ("postconditions_version", 20),
        ("postconditions_version", 21),
        ("postconditions_version", True),
    ],
)
def test_current_defaults_projection_cannot_accept_previous_installation_contract(field, value):
    projection = copy.deepcopy(synthetic_projection({}))
    projection["origin"][field] = value

    class NoSQL:
        def execute(self, *args):
            pytest.fail("obsolete projection reached SQL")

    with pytest.raises(ValueError, match="installation_schema_unresolved"):
        verify_schema(
            NoSQL(), {"owner_role": "fixture_owner", "runtime_role": "fixture_runtime"}, projection
        )


def test_all_three_default_relations_belong_to_the_current_rls_inventory():
    assert set(TABLES) <= set(RLS_TABLES)
    assert len(RLS_TABLES) == len(set(RLS_TABLES))


@pytest.mark.parametrize("field", [0, 1, 2])
def test_current_observation_checks_actual_authority_before_search_path_or_catalog(field):
    class Connection:
        info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)

        def __init__(self):
            self.calls = []

        def execute(self, query):
            self.calls.append(query)
            return self

        def fetchone(self):
            row = ["fixture_owner", "fixture_migration", "application_db"]
            row[field] = "other"
            return tuple(row)

    connection = Connection()
    with pytest.raises(ValueError, match="installation_schema_unresolved"):
        verify_schema(
            connection,
            {
                "owner_role": "fixture_owner",
                "runtime_role": "fixture_runtime",
                "migration_role": "fixture_migration",
                "database_name": "application_db",
            },
            synthetic_projection({}),
        )
    assert connection.calls == ["SELECT current_user,session_user,current_database()"]


def test_c5_relations_belong_to_current_rls_inventory():
    from ai_support.resource_control_schema import TABLES as resource_tables

    assert set(resource_tables) <= set(RLS_TABLES)
