"""Genuine schema producer followed by restricted runtime original verification.

Use --assert=plain. This predicate trial does not qualify authentication custody.
"""

import json
from pathlib import Path

import pytest
from psycopg.rows import dict_row
from tests.integration.test_original_local_operators import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_original_local_operators import objects as objects
from tests.integration.test_original_local_operators import package_resources as package_resources
from tests.integration.test_original_local_operators import provision
from tests.integration.test_original_local_operators import trial as trial
from tests.integration.test_original_local_operators import verifier as verifier

from ai_support.local_operators import runtime_installation
from ai_support.local_operators.runtime_installation import verify_runtime_original

pytestmark = pytest.mark.local_network


def test_genuine_original_schema_is_verified_by_runtime_without_migration_credentials(
    trial, record_property
):
    provision(trial)
    before = trial.rows()
    origin = json.loads(before["local_platforms"][0][0])["original_installation"]
    pin = json.loads(before["local_journal_pins"][0][0])["record"]
    # Diagnostic projection obtained independently; it grants no original authority.
    schema_origin = trial.database.observe("SELECT origin FROM aep.application_schema_origin")[0][0]
    checksums = trial.database.observe(
        "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
    )
    payload = {
        "binding": trial.binding,
        "target": trial.authority["target"],
        "origin": origin,
        "pin_record": pin,
        "schema": {
            "origin": schema_origin,
            "units": [
                {"version": version, "checksum": checksum} for version, checksum in checksums
            ],
        },
    }
    assert schema_origin["postconditions_version"] == 3
    # The SQL verifier gets neither root nor the migration password. Actual
    # connection uses the separately provisioned runtime identity only.
    with trial.database.connect(runtime=True) as connection:
        connection.row_factory = dict_row
        with connection.transaction():
            verify_runtime_original(connection, payload)
            assert connection.row_factory is dict_row
            assert connection.execute("SELECT session_user,current_user").fetchone() == {
                "session_user": trial.binding["runtime_role"],
                "current_user": trial.binding["runtime_role"],
            }
    assert trial.rows() == before
    record_property(
        "runtime_original_product_origin", str(Path(runtime_installation.__file__).resolve())
    )
