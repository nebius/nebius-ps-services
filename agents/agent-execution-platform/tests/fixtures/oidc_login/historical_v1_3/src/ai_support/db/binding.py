"""Validate the application's explicit single-domain database authority."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError
from psycopg.conninfo import conninfo_to_dict


def validate_binding(binding):
    schema = json.loads((Path(__file__).parents[1] / "data/schemas/domain.schema.json").read_text())
    try:
        Draft202012Validator({**schema, "$ref": "#/$defs/DomainDatabaseBinding"}).validate(binding)
    except ValidationError:
        raise ValueError("Invalid database binding") from None
    roles = [binding[key] for key in ("owner_role", "runtime_role", "migration_role")]
    if len(set(roles)) != 3 or any(
        re.fullmatch(r"[a-z][a-z0-9_]{0,62}", role) is None for role in roles
    ):
        raise ValueError("Unsafe database authority")
    if re.fullmatch(r"(?:aep\.)?[a-z][a-z0-9_]{0,62}", binding["migration_ledger"]) is None:
        raise ValueError("Unsafe migration ledger")
    if binding["runtime_secret_ref"] == binding["migration_secret_ref"]:
        raise ValueError("Shared database credential")
    for kind in ("runtime", "migration"):
        if binding[kind + "_database_access"] != [binding["database_name"]]:
            raise ValueError("Cross-domain authority")
    return copy.deepcopy(binding)


def validate_connection(binding, url, kind):
    parameters = conninfo_to_dict(url)
    if (
        parameters.get("user") != binding[kind + "_role"]
        or parameters.get("dbname") != binding["database_name"]
        or parameters.get("options")
        or parameters.get("service")
    ):
        raise ValueError("Connection differs from the declared domain identity")


def check_identity(connection, binding, kind):
    row = connection.execute(
        "SELECT current_user,current_database(),rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication FROM pg_roles WHERE rolname=current_user"
    ).fetchone()
    if row != (
        binding[kind + "_role"],
        binding["database_name"],
        False,
        False,
        False,
        False,
        False,
        False,
    ):
        raise ValueError("Unsafe connected domain identity")
