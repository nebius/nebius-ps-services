"""M47: empty physical allocations and conserved Run reservation accounting."""

from psycopg import sql

from ai_support.resource_reservations.transitions import TRANSITIONS

IDENTITY = """
CREATE FUNCTION aep.resource_identity(parts text[]) RETURNS text
LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
 SELECT encode(sha256(convert_to('[' || string_agg(to_json(value)::text, ',' ORDER BY ordinal) || ']', 'UTF8')), 'hex')
 FROM unnest(parts) WITH ORDINALITY AS elements(value,ordinal)
$$;
"""

TABLES = {
    "resource_pools": """
        pool_id text PRIMARY KEY,
        capacity_kind text NOT NULL, platform_uid text NOT NULL, resource_uid text NOT NULL,
        resource_class text NOT NULL, source_identity jsonb NOT NULL,
        total_limit bigint NOT NULL CHECK (total_limit BETWEEN 1 AND 9007199254740991),
        normal_limit bigint NOT NULL CHECK (normal_limit>=0),
        control_reserve bigint NOT NULL CHECK (control_reserve>=0),
        partitioned bigint NOT NULL DEFAULT 0 CHECK (partitioned BETWEEN 0 AND normal_limit),
        charged bigint NOT NULL DEFAULT 0 CHECK (charged BETWEEN 0 AND partitioned),
        CHECK (normal_limit<=total_limit-control_reserve),
        CHECK (length(platform_uid) BETWEEN 1 AND 512 AND length(resource_uid) BETWEEN 1 AND 512),
        CHECK (pool_id=aep.resource_identity(ARRAY[capacity_kind,platform_uid,resource_uid,resource_class])),
        CHECK ((capacity_kind='node' AND resource_class IN ('cpu_millicores','memory_bytes','processes','active_agents','workspaces','runtime_pods'))
            OR (capacity_kind='volume' AND resource_class IN ('scratch_bytes','persistent_bytes','storage_inodes','output_bytes'))
            OR (capacity_kind='provider' AND resource_class IN ('model_requests','output_bytes'))),
        UNIQUE(capacity_kind,platform_uid,resource_uid,resource_class)
    """,
    "resource_tenant_allocations": """
        pool_id text NOT NULL REFERENCES aep.resource_pools(pool_id), tenant_id text NOT NULL REFERENCES aep.tenants(tenant_id),
        ceiling bigint NOT NULL CHECK (ceiling BETWEEN 1 AND 9007199254740991),
        partitioned bigint NOT NULL DEFAULT 0 CHECK (partitioned BETWEEN 0 AND ceiling),
        charged bigint NOT NULL DEFAULT 0 CHECK (charged BETWEEN 0 AND partitioned),
        PRIMARY KEY(pool_id,tenant_id)
    """,
    "resource_project_allocations": """
        pool_id text NOT NULL, tenant_id text NOT NULL, application_project_id text NOT NULL,
        allocation_id text NOT NULL UNIQUE, policy_digest text NOT NULL CHECK (policy_digest ~ '^[a-f0-9]{64}$'),
        ceiling bigint NOT NULL CHECK (ceiling BETWEEN 1 AND 9007199254740991),
        charged bigint NOT NULL DEFAULT 0 CHECK (charged BETWEEN 0 AND ceiling),
        PRIMARY KEY(pool_id,tenant_id,application_project_id),
        UNIQUE(tenant_id,application_project_id,pool_id,allocation_id),
        FOREIGN KEY(pool_id,tenant_id) REFERENCES aep.resource_tenant_allocations(pool_id,tenant_id),
        FOREIGN KEY(tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id),
        CHECK (allocation_id='pa:' || aep.resource_identity(ARRAY[pool_id,tenant_id,application_project_id]))
    """,
    "resource_vectors": """
        tenant_id text NOT NULL, application_project_id text NOT NULL, operation_id text NOT NULL,
        request_bytes bytea NOT NULL CHECK (octet_length(request_bytes) BETWEEN 1 AND 262144),
        request jsonb NOT NULL, request_digest text NOT NULL, release_evidence_id text UNIQUE,
        PRIMARY KEY(tenant_id,application_project_id,operation_id),
        FOREIGN KEY(tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id),
        CHECK (length(operation_id) BETWEEN 1 AND 512)
    """,
    "resource_release_evidence": """
        evidence_id text PRIMARY KEY CHECK (length(evidence_id) BETWEEN 1 AND 128),
        tenant_id text NOT NULL, application_project_id text NOT NULL, operation_id text NOT NULL,
        request_digest text NOT NULL CHECK (request_digest ~ '^[a-f0-9]{64}$'), snapshot jsonb NOT NULL,
        reason text NOT NULL CHECK (reason IN ('not_created','quiescent')),
        FOREIGN KEY(tenant_id,application_project_id,operation_id)
            REFERENCES aep.resource_vectors(tenant_id,application_project_id,operation_id)
    """,
    "resource_reservations": """
        tenant_id text NOT NULL, application_project_id text NOT NULL, operation_id text NOT NULL,
        pool_id text NOT NULL REFERENCES aep.resource_pools(pool_id), reservation_id text PRIMARY KEY,
        allocation_parent_id text, parent_id text, record jsonb NOT NULL,
        reserved bigint NOT NULL CHECK (reserved BETWEEN 1 AND 9007199254740991),
        consumed bigint NOT NULL DEFAULT 0 CHECK (consumed>=0), uncertain bigint NOT NULL DEFAULT 0 CHECK (uncertain>=0),
        allocated_children bigint NOT NULL DEFAULT 0 CHECK (allocated_children>=0),
        state text NOT NULL DEFAULT 'reserved' CHECK (state IN ('reserved','active','draining','unknown','released')),
        release_reason text, release_receipt_id text,
        UNIQUE(tenant_id,application_project_id,reservation_id),
        UNIQUE(tenant_id,application_project_id,operation_id,pool_id),
        FOREIGN KEY(tenant_id,application_project_id,operation_id) REFERENCES aep.resource_vectors(tenant_id,application_project_id,operation_id),
        FOREIGN KEY(tenant_id,application_project_id,pool_id,allocation_parent_id)
            REFERENCES aep.resource_project_allocations(tenant_id,application_project_id,pool_id,allocation_id),
        FOREIGN KEY(tenant_id,application_project_id,parent_id)
            REFERENCES aep.resource_reservations(tenant_id,application_project_id,reservation_id),
        CHECK ((allocation_parent_id IS NULL) != (parent_id IS NULL)),
        CHECK (reservation_id='rr:' || aep.resource_identity(ARRAY[pool_id,tenant_id,application_project_id,operation_id])),
        CHECK (parent_id IS NULL OR (parent_id LIKE 'rr:%%' AND parent_id!=reservation_id)),
        CHECK (consumed<=reserved AND uncertain<=reserved-consumed AND allocated_children<=reserved-consumed-uncertain),
        CHECK ((state='released' AND consumed=0 AND uncertain=0 AND allocated_children=0
            AND release_reason IN ('not_created','quiescent') AND release_receipt_id IS NOT NULL)
            OR (state!='released' AND release_reason IS NULL AND release_receipt_id IS NULL))
    """,
    "resource_journal": """
        tenant_id text NOT NULL, application_project_id text NOT NULL, operation_id text NOT NULL,
        event text NOT NULL CHECK (event IN ('reserved','released')), record jsonb NOT NULL,
        PRIMARY KEY(tenant_id,application_project_id,operation_id,event),
        FOREIGN KEY(tenant_id,application_project_id,operation_id) REFERENCES aep.resource_vectors(tenant_id,application_project_id,operation_id)
    """,
    "resource_outbox": """
        tenant_id text NOT NULL, application_project_id text NOT NULL, operation_id text NOT NULL,
        event text NOT NULL, record jsonb NOT NULL,
        PRIMARY KEY(tenant_id,application_project_id,operation_id,event),
        FOREIGN KEY(tenant_id,application_project_id,operation_id,event)
            REFERENCES aep.resource_journal(tenant_id,application_project_id,operation_id,event)
    """,
}


def migrate_resource_reservations(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=47").format(ledger)
    ).fetchone():
        return
    connection.execute(IDENTITY)
    connection.execute("REVOKE ALL ON FUNCTION aep.resource_identity(text[]) FROM PUBLIC")
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.resource_identity(text[]) TO {}").format(
            sql.Identifier(runtime)
        )
    )
    for name, definition in TABLES.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        policy = "tenant_id=nullif(current_setting('aep.tenant_id',true),'')"
        if name == "resource_pools":
            policy = "current_setting('aep.resource_pool',true)='physical-v1'"
        elif name != "resource_tenant_allocations":
            policy += (
                " AND application_project_id=nullif(current_setting('aep.project_id',true),'')"
            )
        connection.execute(
            sql.SQL("CREATE POLICY owned ON {} USING ({}) WITH CHECK ({})").format(
                table, sql.SQL(policy), sql.SQL(policy)
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
    # Narrow immutable keys suffice for SELECT FOR UPDATE. No runtime allocation
    # insert, limit/counter change, evidence issuance, DELETE or TRUNCATE grant.
    grants = {
        "resource_pools": "UPDATE(pool_id)",
        "resource_tenant_allocations": "UPDATE(pool_id)",
        "resource_project_allocations": "UPDATE(allocation_id)",
        "resource_vectors": "INSERT(tenant_id,application_project_id,operation_id,request_bytes), UPDATE(release_evidence_id)",
        "resource_reservations": "INSERT(tenant_id,application_project_id,operation_id,pool_id,reservation_id,allocation_parent_id,parent_id,record,reserved), UPDATE(consumed,uncertain,state)",
    }
    for name, grant in grants.items():
        connection.execute(
            sql.SQL("GRANT {} ON {} TO {}").format(
                sql.SQL(grant), sql.Identifier("aep", name), sql.Identifier(runtime)
            )
        )
    connection.execute(
        "ALTER TABLE aep.resource_vectors ADD FOREIGN KEY(release_evidence_id) REFERENCES aep.resource_release_evidence(evidence_id)"
    )
    connection.execute(TRANSITIONS)
    connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (47)").format(ledger))
