"""Fixed v2 enrollment catalogs plus the unchanged current M69 prefix."""

import hashlib

from ai_support.agents.invocation_catalog import verify_schema as verify_invocations
from ai_support.deployment_control.c10_accounting_catalog import verify_schema as verify_c10

from .c10_tail_migration import _checked_binding
from .enrollment_guard import _source_names
from .enrollment_migration import COLUMNS, FUNCTIONS, TABLES
from .enrollment_predecessor_schema import _verify_application_catalog
from .enrollment_records import require

# Frozen from an independent source-DDL reference before any target trial.
EXPECTED_CONSTRAINTS = {
    "domain_enrollment_head": [
        (
            "domain_enrollment_head_bytes",
            "CHECK (((source_bytes >= 0) AND (metadata_bytes >= 0) AND "
            "(reserved_bytes >= 0) AND (source_bytes <= 67108864) AND "
            "(metadata_bytes <= 67108864) AND (reserved_bytes <= 67108864) AND "
            "(((source_bytes + metadata_bytes) + reserved_bytes) <= 67108864)))",
            True,
            True,
            False,
            False,
        ),
        ("domain_enrollment_head_pk", "PRIMARY KEY (singleton)", True, True, False, False),
        (
            "domain_enrollment_head_record",
            "CHECK (((octet_length(record) > 0) AND (octet_length(record) <= 32768)))",
            True,
            True,
            False,
            False,
        ),
        (
            "domain_enrollment_head_rows",
            "CHECK (((source_rows >= 0) AND (metadata_rows >= 0) AND "
            "(reserved_rows >= 0) AND (source_rows <= 4096) AND (metadata_rows <= "
            "4096) AND (reserved_rows <= 4096) AND (((source_rows + "
            "metadata_rows) + reserved_rows) <= 4096)))",
            True,
            True,
            False,
            False,
        ),
        ("domain_enrollment_head_singleton", "CHECK (singleton)", True, True, False, False),
    ],
    "domain_enrollment_operations": [
        (
            "domain_enrollment_operation_action",
            "CHECK ((action = ANY (ARRAY['enroll'::text, 'close'::text])))",
            True,
            True,
            False,
            False,
        ),
        ("domain_enrollment_operation_identity", "UNIQUE (operation_id)", True, True, False, False),
        (
            "domain_enrollment_operation_name",
            "CHECK ((operation_id ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'::text))",
            True,
            True,
            False,
            False,
        ),
        (
            "domain_enrollment_operation_record",
            "CHECK (((octet_length(record) > 0) AND (octet_length(record) <= 16384)))",
            True,
            True,
            False,
            False,
        ),
        ("domain_enrollment_operations_pk", "PRIMARY KEY (action)", True, True, False, False),
    ],
    "domain_enrollment_tail": [
        ("domain_enrollment_tail_pk", "PRIMARY KEY (sequence)", True, True, False, False),
        (
            "domain_enrollment_tail_record",
            "CHECK (((octet_length(record) > 0) AND (octet_length(record) <= 16384)))",
            True,
            True,
            False,
            False,
        ),
        (
            "domain_enrollment_tail_sequence",
            "CHECK (((sequence > 0) AND (sequence <= 4096)))",
            True,
            True,
            False,
            False,
        ),
    ],
}


def verify_forward_catalog(connection, binding):
    owner, runtime, migration = (
        binding[key + "_role"] for key in ("owner", "runtime", "migration")
    )
    require(
        connection.execute("SELECT current_database(),current_user,session_user").fetchone()
        == (binding["database_name"], owner, migration),
        "domain_enrollment_catalog",
    )
    for name, fields in COLUMNS.items():
        relation = "aep." + name
        require(
            connection.execute(
                "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner) "
                "FROM pg_class WHERE oid=to_regclass(%s)",
                (relation,),
            ).fetchone()
            == ("r", "p", True, True, False, owner),
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT a.attname,t.typname,a.attnotnull,pg_get_expr(d.adbin,d.adrelid,false),a.attidentity,a.attgenerated "
                "FROM pg_attribute a JOIN pg_type t ON t.oid=a.atttypid "
                "LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
                "WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
                (relation,),
            ).fetchall()
            == [
                (column, {"boolean": "bool", "bigint": "int8"}.get(kind, kind), True, None, "", "")
                for column, kind in fields
            ],
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred "
                "FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype<>'n' ORDER BY conname",
                (relation,),
            ).fetchall()
            == EXPECTED_CONSTRAINTS[name],
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) "
                "AND (NOT convalidated OR NOT conenforced OR condeferrable OR condeferred OR conparentid<>0 OR coninhcount<>0)",
                (relation,),
            ).fetchone()
            == (0,),
            "domain_enrollment_catalog",
        )
        unique = [
            row[0]
            for row in EXPECTED_CONSTRAINTS[name]
            if row[1].startswith(("PRIMARY KEY", "UNIQUE"))
        ]
        require(
            connection.execute(
                "SELECT c.conname,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate,"
                "i.indpred IS NULL,i.indexprs IS NULL FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid "
                "WHERE c.conrelid=to_regclass(%s) AND c.contype IN ('p','u') ORDER BY c.conname",
                (relation,),
            ).fetchall()
            == [(key, True, True, True, True, True, True, True) for key in unique],
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT count(*) FROM pg_index WHERE indrelid=to_regclass(%s)", (relation,)
            ).fetchone()
            == (len(unique),),
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT polname,polcmd,polpermissive,ARRAY(SELECT pg_get_userbyid(x) FROM unnest(polroles) x),"
                "pg_get_expr(polqual,polrelid,false),pg_get_expr(polwithcheck,polrelid,false) "
                "FROM pg_policy WHERE polrelid=to_regclass(%s) ORDER BY polname",
                (relation,),
            ).fetchall()
            == [
                (
                    "original_owner",
                    "*",
                    True,
                    [owner],
                    f"(SESSION_USER = '{migration}'::name)",
                    f"(SESSION_USER = '{migration}'::name)",
                )
            ],
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT count(*) FROM pg_class c,LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a "
                "WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner",
                (relation,),
            ).fetchone()
            == (0,),
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT count(*) FROM pg_attribute c,LATERAL aclexplode(c.attacl) a "
                "WHERE c.attrelid=to_regclass(%s)",
                (relation,),
            ).fetchone()
            == (0,),
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)",
                (relation,),
            ).fetchone()
            == (0,),
            "domain_enrollment_catalog",
        )
        expected = [
            (
                "immutable",
                "c10_tail_head_guard" if name == TABLES[0] else "enrollment_immutable",
                31 if name == TABLES[0] else 27,
            ),
            ("immutable_truncate", "enrollment_immutable", 34),
        ]
        if name != TABLES[0]:
            expected.insert(0, ("c10_insert", "c10_tail_record_guard", 7))
        require(
            connection.execute(
                "SELECT t.tgname,p.proname,t.tgtype,t.tgenabled,t.tgdeferrable,t.tginitdeferred,t.tgqual IS NULL,"
                "t.tgnargs,t.tgattr::text,t.tgargs,t.tgparentid,n.nspname,t.tgoldtable,t.tgnewtable "
                "FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace "
                "WHERE t.tgrelid=to_regclass(%s) ORDER BY t.tgname",
                (relation,),
            ).fetchall()
            == [
                (trigger, function, mask, "O", False, False, True, 0, "", b"", 0, "aep", None, None)
                for trigger, function, mask in expected
            ],
            "domain_enrollment_catalog",
        )
    for name, (returns, body) in FUNCTIONS.items():
        signature = "aep." + name + "()"
        require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,l.lanname,"
                "pg_get_userbyid(p.proowner),p.proargnames,p.proisstrict,p.proretset,p.proleakproof,p.proparallel,p.pronargdefaults,p.prokind "
                "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
                (signature,),
            ).fetchone()
            == (
                body,
                False,
                ["search_path=pg_catalog, pg_temp"],
                "v",
                returns,
                "plpgsql",
                owner,
                None,
                False,
                False,
                False,
                "u",
                0,
                "f",
            ),
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_proc p,"
                "LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
                "WHERE p.oid=to_regprocedure(%s) AND a.grantee<>p.proowner ORDER BY 1,2",
                (signature,),
            ).fetchall()
            == ([(runtime, "EXECUTE", False)] if name == "enrollment_assert_guard" else []),
            "domain_enrollment_catalog",
        )
        require(
            connection.execute(
                "SELECT count(*) FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname=%s",
                (name,),
            ).fetchone()
            == (1,),
            "domain_enrollment_catalog",
        )
    for relation in _source_names(binding["database_name"]):
        require(
            connection.execute(
                "SELECT t.tgtype,t.tgenabled,t.tgfoid='aep.enrollment_source_guard()'::regprocedure,"
                "t.tgdeferrable,t.tginitdeferred,t.tgqual IS NULL,t.tgnargs,t.tgattr::text,t.tgargs,t.tgparentid "
                "FROM pg_trigger t WHERE t.tgrelid=to_regclass(%s) AND t.tgname='enrollment_guard'",
                (relation,),
            ).fetchall()
            == [(62, "O", True, False, False, True, 0, "", b"", 0)],
            "domain_enrollment_catalog",
        )


# Fixed before target execution; never learned from the database under test.
EXPECTED_FUNCTION_SHA256 = {
    "c10_tail_head_guard": "a4e9aaef8c109732e6f5139039b46c34dbabc6b9a1d5ade6ca7dc0a4f34efa5f",
    "c10_tail_record_guard": "8a8e88fc6be5c3ed84c26e9802c71bd501d7e80bd9f51bbd167f9a66b52e8d15",
}


def verify_c10_tail_storage_forward(connection, binding):
    """Read-only complete affected-catalog verification with current predecessor checks."""
    _checked_binding(connection, binding)
    connection.execute("SET LOCAL search_path=pg_catalog")
    _verify_application_catalog(connection, binding)
    verify_invocations(connection, binding["runtime_role"])
    verify_c10(connection, binding)
    verify_forward_catalog(connection, binding)
    for name, digest in EXPECTED_FUNCTION_SHA256.items():
        rows = connection.execute(
            "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,"
            "l.lanname,pg_get_userbyid(p.proowner),p.proargnames,p.proisstrict,p.proretset,"
            "p.proleakproof,p.proparallel,p.pronargdefaults,p.prokind,oidvectortypes(p.proargtypes),"
            "p.prosupport=0,p.provariadic=0,p.probin IS NULL,p.prosqlbody IS NULL "
            "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang "
            "WHERE p.pronamespace='aep'::regnamespace AND p.proname=%s",
            (name,),
        ).fetchall()
        require(len(rows) == 1, "c10_tail_catalog")
        body, *metadata = rows[0]
        require(hashlib.sha256(body.encode()).hexdigest() == digest, "c10_tail_catalog")
        require(
            tuple(metadata)
            == (
                False,
                ["search_path=pg_catalog, pg_temp"],
                "v",
                "trigger",
                "plpgsql",
                binding["owner_role"],
                None,
                False,
                False,
                False,
                "u",
                0,
                "f",
                "",
                True,
                True,
                True,
                True,
            ),
            "c10_tail_catalog",
        )
        require(
            connection.execute(
                "SELECT count(*) FROM pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x "
                "WHERE p.oid=to_regprocedure(%s) AND x.grantee<>p.proowner",
                ("aep." + name + "()",),
            ).fetchone()
            == (0,),
            "c10_tail_catalog",
        )
    require(
        connection.execute(
            "SELECT c.relname,t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
            "WHERE t.tgfoid=ANY(ARRAY['aep.c10_tail_head_guard()'::regprocedure,'aep.c10_tail_record_guard()'::regprocedure]) ORDER BY 1,2"
        ).fetchall()
        == [
            ("domain_enrollment_head", "immutable"),
            ("domain_enrollment_operations", "c10_insert"),
            ("domain_enrollment_tail", "c10_insert"),
        ],
        "c10_tail_catalog",
    )
