"""Closed forward amount catalogs; installed registration remains unavailable."""

import copy
import hashlib

from psycopg import sql

from ai_support.cloud_workspaces.archive_lifecycle_schema import (
    predecessor_projection as archive_projection,
)
from ai_support.contracts import canonical_json
from ai_support.db import current_source_registration_schema as application

from .enrollment_forward import _binding
from .model_call_transitions import FUNCTIONS, PREDECESSOR_FUNCTIONS

COLUMNS = {
    "budget_allocations": ("model_calls_limit", "model_calls_partitioned"),
    "budget_projects": ("model_calls_limit", "model_calls_partitioned"),
    "budget_envelopes": ("model_calls_limit", "model_calls_held", "model_calls_children"),
}
CONSTRAINTS = {}
for _table, _columns in COLUMNS.items():
    _arguments = ", ".join(_columns)
    _function = "budget_conserved" if len(_columns) == 3 else "budget_partitioned"
    CONSTRAINTS[_table] = (
        f"CHECK (((num_nonnulls({_arguments}) = 0) OR "
        f"((num_nonnulls({_arguments}) = {len(_columns)}) AND aep.{_function}({_arguments}))))"
    )

# Frozen independent M3 source-DDL references, authenticated by the immutable M3
# verifier before the first successor trial. Never computed from a target.
M3_CATALOG_SHA256 = {
    "knowledge_db": "02e21b036c0860b4866e6da17eb07b555c7adc1132f10a1606b159d14edbb0b0",
    "memory_db": "a6706be86c96904b6157e14f0cff45428fe06a67af84325d9dbc9109343dc25f",
}
VERSIONS = {"application_db": 73, "knowledge_db": 4, "memory_db": 4}


def _require(value):
    if not value:
        raise ValueError("domain_model_call_catalog")


def _digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def predecessor_projection(catalog):
    """Reverse exactly the declared delta in a copy, preserving every other byte."""
    result = copy.deepcopy(catalog)
    for name, columns in COLUMNS.items():
        table = result["tables"]["aep." + name]
        expected = [(column, "bigint", False, "", "", False, None, True) for column in columns]
        _require(table["columns"][-len(columns) :] == expected)
        del table["columns"][-len(columns) :]
        constraints = {row[0]: row for row in table["constraints"]}
        _require(len(constraints) == len(table["constraints"]))
        key = name + "_model_calls"
        _require(
            constraints.pop(key, None)
            == (
                key,
                "c",
                CONSTRAINTS[name],
                True,
                True,
                False,
                False,
                False,
                True,
                0,
                True,
                False,
            )
        )
        table["constraints"] = sorted(constraints.values())
    changed = set()
    functions = []
    for row in result["functions"]:
        if row[0] in FUNCTIONS:
            definition = FUNCTIONS[row[0]]
            arguments = ", ".join(part.split()[1] for part in definition[0].split(",") if part)
            if row[1] == arguments:
                _require(
                    row[0] not in changed
                    and row[2] == hashlib.sha256(definition[-1].encode()).hexdigest()
                )
                changed.add(row[0])
                previous = hashlib.sha256(PREDECESSOR_FUNCTIONS[row[0]][-1].encode()).hexdigest()
                row = (*row[:2], previous, *row[3:])
        functions.append(row)
    _require(changed == set(FUNCTIONS))
    result["functions"] = functions
    return result


def _checked_binding(connection, binding, maximum):
    _require(type(binding) is dict and binding.get("database_name") in VERSIONS)
    domain = binding["database_name"]
    _require(type(maximum) is int and maximum in (VERSIONS[domain] - 1, VERSIONS[domain]))
    ledger_name = domain.removesuffix("_db") + "_migrations"
    _require(binding.get("migration_ledger") == "aep." + ledger_name)
    ledger = sql.Identifier("aep", ledger_name)
    observed = _binding(connection, ledger, binding["runtime_role"], domain)
    _require(all(binding.get(key) == value for key, value in observed.items()))
    _require(connection.execute("SHOW search_path").fetchone() == ("pg_catalog",))
    _require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        == [(n,) for n in range(1, maximum + 1)]
    )
    # No existing installation origin is rewritten or treated as this successor.
    for name in ("application_migration_checksums", "domain_migration_checksums"):
        if connection.execute("SELECT to_regclass(%s)", ("aep." + name,)).fetchone() != (None,):
            raise ValueError("domain_model_call_installed_registration_unavailable")
    return domain


def _verify(connection, binding, maximum, *, successor):
    domain = _checked_binding(connection, binding, maximum)
    catalog = application._catalog(connection, binding)
    if successor:
        catalog = predecessor_projection(catalog)
    if domain == "application_db":
        # Undo Domain first, then the already required Archive delta. M71 alone
        # cannot qualify as the M72 predecessor, nor can M72 qualify as M73.
        catalog = archive_projection(catalog)
        expected = application.ORDINARY_CATALOG_SHA256
    else:
        expected = M3_CATALOG_SHA256[domain]
    _require(_digest(catalog) == expected)


def verify_predecessor_catalog(connection, binding):
    _verify(connection, binding, VERSIONS[binding["database_name"]] - 1, successor=False)


def verify_component_catalog(connection, binding):
    _verify(connection, binding, VERSIONS[binding["database_name"]] - 1, successor=True)


def verify_migration_catalog(connection, binding):
    _verify(connection, binding, VERSIONS[binding["database_name"]], successor=True)


def verify_installed_catalog(connection, binding):
    """Closed until ordinary registration selects checksums and new origins."""
    raise ValueError("domain_model_call_installed_registration_unavailable")
