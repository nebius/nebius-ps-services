"""Empty shared domain budget tables; application M57, knowledge/memory M2."""

from psycopg import sql

from ai_support.domain_budgets.transitions import FUNCTIONS, PRIMITIVES

DIMENSIONS = ("tokens", "tool_calls", "cost_microunits")
# (column, SQL type, nullable, SQL default); fixed catalog expectations reuse this
# source description, never a mutable database-generated baseline.
SCOPE = [("tenant_id", "text", False, None), ("application_project_id", "text", False, None)]
COLUMNS = {
    "budget_allocations": [
        SCOPE[0],
        ("domain", "text", False, "current_database()"),
        ("policy_digest", "text", False, None),
        ("window_id", "text", False, None),
        ("recovery_id", "text", False, None),
        ("window_start", "timestamptz", False, None),
        ("window_end", "timestamptz", False, None),
        ("fence", "bigint", False, "1"),
        ("closed", "boolean", False, "false"),
        ("fence_receipt", "jsonb", True, None),
    ],
    "budget_projects": list(SCOPE),
    "budget_envelopes": [
        *SCOPE,
        ("envelope_id", "text", False, None),
        ("parent_id", "text", True, None),
        ("root_id", "text", False, None),
        ("owner_kind", "text", False, None),
        ("owner_id", "text", False, None),
        ("revision", "bigint", False, "1"),
        ("deadline", "timestamptz", False, None),
        ("path", "text[]", False, "'{}'::text[]"),
    ],
    "budget_requests": [
        *SCOPE,
        ("request_id", "text", False, None),
        ("envelope_id", "text", False, None),
        ("semantic", "jsonb", False, None),
        ("receipt", "jsonb", False, None),
    ],
    "budget_operations": [
        *SCOPE,
        ("operation_id", "text", False, None),
        ("request_id", "text", False, None),
    ],
    "budget_intents": [
        *SCOPE,
        ("request_id", "text", False, None),
        ("record", "jsonb", False, None),
    ],
}
for _table in ("budget_allocations", "budget_projects", "budget_envelopes"):
    for _dimension in DIMENSIONS:
        COLUMNS[_table].append((_dimension + "_limit", "bigint", False, None))
        for _counter in ("held", "children") if _table == "budget_envelopes" else ("partitioned",):
            COLUMNS[_table].append((_dimension + "_" + _counter, "bigint", False, "0"))

CONSTRAINTS = {
    "budget_allocations": {
        "budget_allocation_pk": "PRIMARY KEY (tenant_id)",
        "budget_allocation_domain": "CHECK (aep.budget_domain(domain))",
        "budget_allocation_policy": "CHECK (aep.budget_digest(policy_digest))",
        "budget_allocation_window": "CHECK (aep.budget_window(window_start, window_end))",
        "budget_allocation_fence": "CHECK (aep.budget_positive(fence))",
    },
    "budget_projects": {
        "budget_project_pk": "PRIMARY KEY (tenant_id, application_project_id)",
        "budget_project_allocation": "FOREIGN KEY (tenant_id) REFERENCES aep.budget_allocations(tenant_id)",
    },
    "budget_envelopes": {
        "budget_envelope_pk": "PRIMARY KEY (tenant_id, application_project_id, envelope_id)",
        "budget_envelope_owner": "UNIQUE (tenant_id, application_project_id, owner_kind, owner_id)",
        "budget_envelope_project": "FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.budget_projects(tenant_id, application_project_id)",
        "budget_envelope_parent": "FOREIGN KEY (tenant_id, application_project_id, parent_id) REFERENCES aep.budget_envelopes(tenant_id, application_project_id, envelope_id)",
        "budget_envelope_root": "FOREIGN KEY (tenant_id, application_project_id, root_id) REFERENCES aep.budget_envelopes(tenant_id, application_project_id, envelope_id)",
        "budget_envelope_kind": "CHECK (aep.budget_owner(owner_kind))",
        "budget_envelope_revision": "CHECK (aep.budget_positive(revision))",
        "budget_envelope_deadline": "CHECK (aep.budget_time(deadline))",
    },
    "budget_requests": {
        "budget_request_pk": "PRIMARY KEY (tenant_id, application_project_id, request_id)",
        "budget_request_envelope": "FOREIGN KEY (tenant_id, application_project_id, envelope_id) REFERENCES aep.budget_envelopes(tenant_id, application_project_id, envelope_id)",
    },
    "budget_operations": {
        "budget_operation_pk": "PRIMARY KEY (tenant_id, application_project_id, operation_id)",
        "budget_operation_request": "FOREIGN KEY (tenant_id, application_project_id, request_id) REFERENCES aep.budget_requests(tenant_id, application_project_id, request_id)",
    },
    "budget_intents": {
        "budget_intent_pk": "PRIMARY KEY (tenant_id, application_project_id, request_id)",
        "budget_intent_request": "FOREIGN KEY (tenant_id, application_project_id, request_id) REFERENCES aep.budget_requests(tenant_id, application_project_id, request_id)",
    },
}
for _table, _columns in COLUMNS.items():
    for _name, _kind, _nullable, _default in _columns:
        if _kind == "text" and _name not in {"domain", "policy_digest", "owner_kind"}:
            CONSTRAINTS[_table][_table + "_" + _name] = f"CHECK (aep.budget_text({_name}))"
    if _table in {"budget_allocations", "budget_projects", "budget_envelopes"}:
        for _dimension in DIMENSIONS:
            _usage = (
                f"{_dimension}_held, {_dimension}_children"
                if _table == "budget_envelopes"
                else f"{_dimension}_partitioned"
            )
            CONSTRAINTS[_table][_table + "_" + _dimension] = (
                f"CHECK (aep.{'budget_conserved' if _table == 'budget_envelopes' else 'budget_partitioned'}({_dimension}_limit, {_usage}))"
            )


def _functions(connection, definitions):
    for name, (arguments, result, language, volatility, definer, body) in definitions.items():
        connection.execute(
            f"CREATE FUNCTION aep.{name}({arguments}) RETURNS {result} LANGUAGE {language} "
            f"{volatility} {'SECURITY DEFINER' if definer else 'SECURITY INVOKER'} "
            f"SET search_path=pg_catalog,pg_temp AS $body${body}$body$"
        )
        types = (
            ",".join(part.strip().split()[-1] for part in arguments.split(",")) if arguments else ""
        )
        connection.execute(f"REVOKE ALL ON FUNCTION aep.{name}({types}) FROM PUBLIC")


def _migrate(connection, ledger, runtime, version, domain):
    if connection.execute("SELECT current_database()").fetchone() != (domain,):
        raise ValueError("domain_budget_database")
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=%s").format(ledger), (version,)
    ).fetchone():
        return
    _functions(connection, PRIMITIVES)
    for name, columns in COLUMNS.items():
        definitions = [
            column
            + " "
            + kind
            + ("" if nullable else " NOT NULL")
            + (" DEFAULT " + default if default is not None else "")
            for column, kind, nullable, default in columns
        ]
        definitions += [f"CONSTRAINT {key} {value}" for key, value in CONSTRAINTS[name].items()]
        connection.execute(f"CREATE TABLE aep.{name} ({','.join(definitions)})")
        connection.execute(f"ALTER TABLE aep.{name} ENABLE ROW LEVEL SECURITY")
        connection.execute(f"ALTER TABLE aep.{name} FORCE ROW LEVEL SECURITY")
        predicate = "tenant_id=nullif(current_setting('aep.tenant_id',true),'')"
        if name != "budget_allocations":
            predicate += (
                " AND application_project_id=nullif(current_setting('aep.project_id',true),'')"
            )
        connection.execute(
            f"CREATE POLICY scoped ON aep.{name} USING ({predicate}) WITH CHECK ({predicate})"
        )
        connection.execute(
            sql.SQL("GRANT SELECT ON {} TO {}").format(
                sql.Identifier("aep", name), sql.Identifier(runtime)
            )
        )
    _functions(connection, FUNCTIONS)
    for name in COLUMNS:
        connection.execute(
            f"CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.{name} FOR EACH ROW EXECUTE FUNCTION aep.budget_immutable()"
        )
        connection.execute(
            f"CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON aep.{name} FOR EACH STATEMENT EXECUTE FUNCTION aep.budget_immutable()"
        )
    for name in ("budget_allocations", "budget_projects", "budget_envelopes"):
        connection.execute(
            f"CREATE TRIGGER partition BEFORE INSERT ON aep.{name} FOR EACH ROW EXECUTE FUNCTION aep.budget_partition()"
        )
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.budget_reserve(jsonb) TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (%s)").format(ledger), (version,))


def migrate_application_budgets(connection, ledger, runtime):
    _migrate(connection, ledger, runtime, 57, "application_db")


def migrate_knowledge_budgets(connection, ledger, runtime):
    _migrate(connection, ledger, runtime, 2, "knowledge_db")


def migrate_memory_budgets(connection, ledger, runtime):
    _migrate(connection, ledger, runtime, 2, "memory_db")
