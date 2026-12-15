"""Canonical enrollment catalog DDL shared by ordinary migration and explicit fixtures."""

from psycopg import sql

from ai_support.db.allocation_inventory_migration import _role
from ai_support.domain_budgets.transitions import FUNCTIONS as HISTORICAL_BUDGET_FUNCTIONS

from .enrollment_guard import ASSERT_BODY, _source_names
from .enrollment_records import DOMAINS, require

TABLES = ("domain_enrollment_head", "domain_enrollment_operations", "domain_enrollment_tail")
COLUMNS = {
    TABLES[0]: (
        ("singleton", "boolean"),
        ("record", "bytea"),
        ("source_rows", "bigint"),
        ("source_bytes", "bigint"),
        ("metadata_rows", "bigint"),
        ("metadata_bytes", "bigint"),
        ("reserved_rows", "bigint"),
        ("reserved_bytes", "bigint"),
    ),
    TABLES[1]: (("action", "text"), ("operation_id", "text"), ("record", "bytea")),
    TABLES[2]: (("sequence", "bigint"), ("record", "bytea")),
}
CONSTRAINTS = {
    TABLES[0]: {
        "domain_enrollment_head_pk": "PRIMARY KEY (singleton)",
        "domain_enrollment_head_singleton": "CHECK (singleton)",
        "domain_enrollment_head_record": "CHECK ((octet_length(record) > 0) AND (octet_length(record) <= 32768))",
        "domain_enrollment_head_rows": "CHECK (source_rows >= 0 AND metadata_rows >= 0 AND reserved_rows >= 0 AND source_rows <= 4096 AND metadata_rows <= 4096 AND reserved_rows <= 4096 AND source_rows + metadata_rows + reserved_rows <= 4096)",
        "domain_enrollment_head_bytes": "CHECK (source_bytes >= 0 AND metadata_bytes >= 0 AND reserved_bytes >= 0 AND source_bytes <= 67108864 AND metadata_bytes <= 67108864 AND reserved_bytes <= 67108864 AND source_bytes + metadata_bytes + reserved_bytes <= 67108864)",
    },
    TABLES[1]: {
        "domain_enrollment_operations_pk": "PRIMARY KEY (action)",
        "domain_enrollment_operation_identity": "UNIQUE (operation_id)",
        "domain_enrollment_operation_action": "CHECK (action IN ('enroll','close'))",
        "domain_enrollment_operation_name": "CHECK (operation_id ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$')",
        "domain_enrollment_operation_record": "CHECK ((octet_length(record) > 0) AND (octet_length(record) <= 16384))",
    },
    TABLES[2]: {
        "domain_enrollment_tail_pk": "PRIMARY KEY (sequence)",
        "domain_enrollment_tail_sequence": "CHECK (sequence > 0 AND sequence <= 4096)",
        "domain_enrollment_tail_record": "CHECK ((octet_length(record) > 0) AND (octet_length(record) <= 16384))",
    },
}

IMMUTABLE_BODY = "BEGIN RAISE EXCEPTION 'domain_enrollment_immutable'; END;\n"
SOURCE_BODY = """
BEGIN
 PERFORM aep.enrollment_assert_guard();
 -- Original inventory capture currently refuses unsupported retained owners.
 -- An old storage API cannot manufacture the missing current liability producer.
 RAISE EXCEPTION 'domain_enrollment_source_owner_unavailable';
END;
"""
HEAD_BODY = """
DECLARE old_record jsonb; new_record jsonb;
BEGIN
 PERFORM aep.enrollment_assert_guard();
 IF TG_OP NOT IN ('INSERT','UPDATE') THEN RAISE EXCEPTION 'domain_enrollment_immutable'; END IF;
 new_record:=convert_from(NEW.record,'UTF8')::jsonb;
 IF jsonb_typeof(new_record) IS DISTINCT FROM 'object'
    OR new_record->>'authority_sha256' !~ '^[0-9a-f]{64}$'
    OR new_record->>'tail_sha256' !~ '^[0-9a-f]{64}$'
    OR new_record#>>'{authority,domain}' IS DISTINCT FROM current_database()
 THEN RAISE EXCEPTION 'domain_enrollment_record'; END IF;
 IF TG_OP='INSERT' THEN
  IF new_record->>'state' IS DISTINCT FROM 'enrolled'
     OR new_record->'revision' IS DISTINCT FROM '1'::jsonb
     OR new_record->'fence' IS DISTINCT FROM '1'::jsonb
     OR NEW.reserved_rows<>2 OR NEW.reserved_bytes<>98304
  THEN RAISE EXCEPTION 'domain_enrollment_initial'; END IF;
 ELSE
  old_record:=convert_from(OLD.record,'UTF8')::jsonb;
  IF old_record->>'state' IS DISTINCT FROM 'enrolled'
     OR new_record->>'state' IS DISTINCT FROM 'closed'
     OR new_record->'authority' IS DISTINCT FROM old_record->'authority'
     OR new_record->'authority_sha256' IS DISTINCT FROM old_record->'authority_sha256'
     OR new_record->'inventory_sha256' IS DISTINCT FROM old_record->'inventory_sha256'
     OR (new_record->>'revision')::bigint IS DISTINCT FROM (old_record->>'revision')::bigint+1
     OR (new_record->>'fence')::bigint IS DISTINCT FROM (old_record->>'fence')::bigint+1
     OR NEW.reserved_rows<>0 OR NEW.reserved_bytes<>0
     OR NEW.source_rows<>OLD.source_rows OR NEW.source_bytes<>OLD.source_bytes
     OR NEW.metadata_rows<>OLD.metadata_rows+2
     OR NEW.metadata_bytes<OLD.metadata_bytes
     OR NEW.metadata_bytes>OLD.metadata_bytes+OLD.reserved_bytes
  THEN RAISE EXCEPTION 'domain_enrollment_terminal'; END IF;
 END IF;
 RETURN NEW;
END;
"""

FUNCTIONS = {
    "enrollment_assert_guard": ("void", ASSERT_BODY),
    "enrollment_immutable": ("trigger", IMMUTABLE_BODY),
    "enrollment_source_guard": ("trigger", SOURCE_BODY),
    "enrollment_head_guard": ("trigger", HEAD_BODY),
}


def _forward_budget_functions():
    """Replace the sole callable, preserving its body after an early assertion."""
    result = {}
    for name, definition in HISTORICAL_BUDGET_FUNCTIONS.items():
        arguments, returns, language, volatility, definer, body = definition
        if name in ("budget_lock", "budget_partition", "budget_fence", "budget_reserve"):
            require(language == "plpgsql" and "BEGIN\n" in body)
            body = body.replace("BEGIN\n", "BEGIN\n PERFORM aep.enrollment_assert_guard();\n", 1)
        result[name] = arguments, returns, language, volatility, definer, body
    return result


BUDGET_FUNCTIONS = _forward_budget_functions()


def install_catalog(connection, binding):
    """Install exact source definitions; caller owns transaction and authority.

    A supplied connection never confers enrollment or installation custody.
    """
    owner, migration, runtime = (
        _role(binding[name + "_role"]) for name in ("owner", "migration", "runtime")
    )
    domain = binding["database_name"]
    require(domain in DOMAINS and len({owner, migration, runtime}) == 3)
    require(
        connection.execute("SELECT current_database(),current_user,session_user").fetchone()
        == (domain, owner, migration)
    )
    require(
        all(
            connection.execute("SELECT to_regclass(%s)", ("aep." + name,)).fetchone() == (None,)
            for name in TABLES
        )
    )
    for name, (returns, body) in FUNCTIONS.items():
        connection.execute(
            f"CREATE FUNCTION aep.{name}() RETURNS {returns} LANGUAGE plpgsql "
            f"SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $body${body}$body$"
        )
        connection.execute(f"REVOKE ALL ON FUNCTION aep.{name}() FROM PUBLIC")
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.enrollment_assert_guard() TO {}").format(
            sql.Identifier(runtime)
        )
    )
    for name, fields in COLUMNS.items():
        definitions = [f"{column} {kind} NOT NULL" for column, kind in fields]
        definitions += [
            f"CONSTRAINT {constraint} {definition}"
            for constraint, definition in CONSTRAINTS[name].items()
        ]
        connection.execute(f"CREATE TABLE aep.{name} ({','.join(definitions)})")
        connection.execute(f"ALTER TABLE aep.{name} ENABLE ROW LEVEL SECURITY")
        connection.execute(f"ALTER TABLE aep.{name} FORCE ROW LEVEL SECURITY")
        connection.execute(
            sql.SQL(
                "CREATE POLICY original_owner ON aep.{} TO {} "
                "USING (session_user={}) WITH CHECK (session_user={})"
            ).format(
                sql.Identifier(name),
                sql.Identifier(owner),
                sql.Literal(migration),
                sql.Literal(migration),
            )
        )
        trigger = "enrollment_head_guard" if name == TABLES[0] else "enrollment_immutable"
        events = "INSERT OR UPDATE OR DELETE" if name == TABLES[0] else "UPDATE OR DELETE"
        connection.execute(
            f"CREATE TRIGGER immutable BEFORE {events} ON aep.{name} "
            f"FOR EACH ROW EXECUTE FUNCTION aep.{trigger}()"
        )
        connection.execute(
            f"CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON aep.{name} "
            "FOR EACH STATEMENT EXECUTE FUNCTION aep.enrollment_immutable()"
        )
    for relation in _source_names(domain):
        connection.execute(
            f"CREATE TRIGGER enrollment_guard BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
            f"ON {relation} FOR EACH STATEMENT EXECUTE FUNCTION aep.enrollment_source_guard()"
        )
    if domain != "application_db":
        for relation in _source_names(domain):
            connection.execute(
                sql.SQL(
                    "CREATE POLICY allocation_inventory_original ON {} AS PERMISSIVE FOR SELECT TO {} "
                    "USING (session_user={})"
                ).format(
                    sql.Identifier(*relation.split(".")),
                    sql.Identifier(owner),
                    sql.Literal(migration),
                )
            )
    for name, definition in BUDGET_FUNCTIONS.items():
        if definition == HISTORICAL_BUDGET_FUNCTIONS[name]:
            continue
        arguments, returns, language, volatility, definer, body = definition
        connection.execute(
            f"CREATE OR REPLACE FUNCTION aep.{name}({arguments}) RETURNS {returns} "
            f"LANGUAGE {language} {volatility} "
            f"SECURITY {'DEFINER' if definer else 'INVOKER'} "
            f"SET search_path=pg_catalog,pg_temp AS $body${body}$body$"
        )


def install_forward_fixture(connection, binding):
    """Explicit fixture setup using the same DDL; confers no original authority."""
    install_catalog(connection, binding)
