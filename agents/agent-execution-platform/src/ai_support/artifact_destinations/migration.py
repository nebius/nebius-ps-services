"""M59: immutable artifact destination drafts, with no publication authority."""

from psycopg import sql

SCOPE = [
    (name, "text", False, None)
    for name in ("tenant_id", "application_project_id", "destination_id", "environment_id")
]
COLUMNS = {
    "artifact_destination_revisions": [
        *SCOPE,
        ("revision", "bigint", False, None),
        ("configuration_bytes", "bytea", False, None),
        ("configuration_digest", "text", False, None),
        ("connection_id", "text", False, None),
        ("record", "jsonb", False, None),
    ],
    "artifact_destination_heads": [
        *SCOPE,
        ("revision", "bigint", False, None),
        ("page_key", "bytea", False, None),
    ],
}
CONSTRAINTS = {
    "artifact_destination_revisions": {
        "artifact_destination_revision_pk": "PRIMARY KEY (tenant_id, application_project_id, destination_id, revision)",
        "artifact_destination_revision_scope": "UNIQUE (tenant_id, application_project_id, destination_id, environment_id, revision)",
        "artifact_destination_revision_project": "FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.access_projects(tenant_id, application_project_id)",
        "artifact_destination_revision_transport": "FOREIGN KEY (tenant_id, application_project_id, connection_id) REFERENCES aep.credential_connections(tenant_id, application_project_id, connection_id)",
        "artifact_destination_revision_number": "CHECK (((revision >= 1) AND (revision <= '9007199254740991'::bigint)))",
        "artifact_destination_revision_bytes": "CHECK (((octet_length(configuration_bytes) >= 1) AND (octet_length(configuration_bytes) <= 1048576)))",
        "artifact_destination_revision_digest": "CHECK ((configuration_digest = encode(sha256(configuration_bytes), 'hex'::text)))",
    },
    "artifact_destination_heads": {
        "artifact_destination_head_pk": "PRIMARY KEY (tenant_id, application_project_id, destination_id)",
        "artifact_destination_head_revision": "FOREIGN KEY (tenant_id, application_project_id, destination_id, environment_id, revision) REFERENCES aep.artifact_destination_revisions(tenant_id, application_project_id, destination_id, environment_id, revision)",
        "artifact_destination_head_number": "CHECK (((revision >= 1) AND (revision <= '9007199254740991'::bigint)))",
        "artifact_destination_head_page": "CHECK ((page_key = sha256(convert_to(destination_id, 'UTF8'::name))))",
    },
}

FUNCTIONS = {
    "artifact_destination_revision_guard": """
DECLARE proposal jsonb; expected jsonb; binding jsonb;
  previous aep.artifact_destination_heads%ROWTYPE; row_record record;
  canonical text; target_kind text;
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Artifact destination history is immutable';
  END IF;
  proposal := convert_from(NEW.configuration_bytes,'UTF8')::jsonb;
  IF jsonb_typeof(proposal) IS DISTINCT FROM 'object'
    OR NOT (proposal ?& ARRAY['connection_id','repository_resource_id','artifact_kind','visibility','conflict_control'])
    OR proposal - ARRAY['connection_id','repository_resource_id','artifact_kind','visibility','conflict_control'] <> '{}'::jsonb
    OR jsonb_typeof(proposal->'connection_id') IS DISTINCT FROM 'string'
    OR jsonb_typeof(proposal->'repository_resource_id') IS DISTINCT FROM 'string'
    OR jsonb_typeof(proposal->'artifact_kind') IS DISTINCT FROM 'string'
    OR jsonb_typeof(proposal->'visibility') IS DISTINCT FROM 'string'
    OR jsonb_typeof(proposal->'conflict_control') IS DISTINCT FROM 'string'
    OR proposal->>'connection_id' IS DISTINCT FROM NEW.connection_id THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid artifact destination configuration';
  END IF;
  IF char_length(NEW.connection_id) NOT BETWEEN 1 AND 512
    OR char_length(proposal->>'repository_resource_id') NOT BETWEEN 1 AND 512
    OR proposal->>'artifact_kind' NOT IN ('oci_image','oci_chart','helm_chart','release_asset')
    OR proposal->>'visibility' NOT IN ('private','public')
    OR proposal->>'conflict_control' NOT IN ('unqualified','server_immutable','conditional_create') THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid artifact destination bounds';
  END IF;
  canonical := '{"artifact_kind":' || to_json(proposal->>'artifact_kind')::text ||
    ',"conflict_control":' || to_json(proposal->>'conflict_control')::text ||
    ',"connection_id":' || to_json(NEW.connection_id)::text ||
    ',"repository_resource_id":' || to_json(proposal->>'repository_resource_id')::text ||
    ',"visibility":' || to_json(proposal->>'visibility')::text || '}';
  IF convert_to(canonical,'UTF8') IS DISTINCT FROM NEW.configuration_bytes THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Artifact destination configuration is not canonical';
  END IF;
  IF EXISTS (SELECT 1 FROM unnest(ARRAY[NEW.tenant_id,NEW.application_project_id,NEW.destination_id,NEW.environment_id]) AS ident
    WHERE char_length(ident) NOT BETWEEN 1 AND 512) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid artifact destination identity';
  END IF;
  SELECT * INTO previous FROM aep.artifact_destination_heads
    WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
      AND destination_id=NEW.destination_id FOR UPDATE;
  IF (FOUND AND (NEW.revision<>previous.revision+1 OR NEW.environment_id<>previous.environment_id))
    OR (NOT FOUND AND NEW.revision<>1) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid artifact destination successor';
  END IF;
  SELECT environment_id,record INTO row_record FROM aep.credential_connections
    WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
      AND connection_id=NEW.connection_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Artifact destination connection is unavailable';
  END IF;
  binding := row_record.record;
  target_kind := CASE proposal->>'artifact_kind'
    WHEN 'oci_image' THEN 'oci_registry' WHEN 'oci_chart' THEN 'oci_registry'
    WHEN 'helm_chart' THEN 'helm_repository' WHEN 'release_asset' THEN 'provider_api' END;
  IF binding->>'tenant_id' IS DISTINCT FROM NEW.tenant_id
    OR binding->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
    OR binding->>'environment_id' IS DISTINCT FROM NEW.environment_id
    OR row_record.environment_id IS DISTINCT FROM NEW.environment_id
    OR binding->>'connection_id' IS DISTINCT FROM NEW.connection_id
    OR binding->>'owner_scope' IS DISTINCT FROM 'project'
    OR binding->>'state' IS DISTINCT FROM 'reserved'
    OR binding#>>'{target,kind}' IS DISTINCT FROM target_kind
    OR EXISTS (SELECT 1 FROM aep.connection_disconnections WHERE tenant_id=NEW.tenant_id
      AND application_project_id=NEW.application_project_id AND connection_id=NEW.connection_id) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid artifact destination connection';
  END IF;
  expected := proposal || jsonb_build_object('tenant_id',NEW.tenant_id,
    'application_project_id',NEW.application_project_id,'environment_id',NEW.environment_id,
    'destination_id',NEW.destination_id,'revision',NEW.revision,
    'configuration_digest',NEW.configuration_digest,'state','draft',
    'configuration_review_evidence_ref',NULL,'conflict_evidence_ref',NULL,'publisher_ownership_evidence_ref',NULL);
  IF NEW.record IS DISTINCT FROM expected THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid artifact destination projection';
  END IF;
  RETURN NEW;
END
""",
    "artifact_destination_head_guard": """
BEGIN
  IF TG_OP NOT IN ('INSERT','UPDATE') OR (TG_OP='INSERT' AND NEW.revision<>1) OR
    (TG_OP='UPDATE' AND ((to_jsonb(NEW)-'revision') IS DISTINCT FROM (to_jsonb(OLD)-'revision')
      OR NEW.revision<>OLD.revision+1)) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid repository head';
  END IF;
  RETURN NEW;
END
""",
    "artifact_destination_committed_guard": """
BEGIN
  IF NOT EXISTS (SELECT 1 FROM aep.artifact_destination_heads WHERE tenant_id=NEW.tenant_id
    AND application_project_id=NEW.application_project_id AND destination_id=NEW.destination_id
    AND environment_id=NEW.environment_id AND revision>=NEW.revision) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Artifact destination revision has no committed head';
  END IF;
  RETURN NULL;
END
""",
    "artifact_destination_truncate_guard": """
BEGIN
  RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Artifact destination history is immutable';
END
""",
}
TRIGGERS = {
    "artifact_destination_revisions": [
        (
            "artifact_destination_revision_guard",
            "artifact_destination_revision_guard",
            31,
            False,
            False,
        ),
        (
            "artifact_destination_revision_committed",
            "artifact_destination_committed_guard",
            5,
            True,
            True,
        ),
        (
            "artifact_destination_revision_truncate",
            "artifact_destination_truncate_guard",
            34,
            False,
            False,
        ),
    ],
    "artifact_destination_heads": [
        ("artifact_destination_head_guard", "artifact_destination_head_guard", 31, False, False),
        (
            "artifact_destination_head_truncate",
            "artifact_destination_truncate_guard",
            34,
            False,
            False,
        ),
    ],
}


def migrate_artifact_destinations(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=59").format(ledger)
    ).fetchone():
        return
    for table, columns in COLUMNS.items():
        definitions = [
            sql.SQL("{} {}{}").format(
                sql.Identifier(name), sql.SQL(kind), sql.SQL("" if nullable else " NOT NULL")
            )
            for name, kind, nullable, _default in columns
        ]
        definitions += [
            sql.SQL("CONSTRAINT {} {}").format(sql.Identifier(name), sql.SQL(body))
            for name, body in CONSTRAINTS[table].items()
        ]
        connection.execute(
            sql.SQL("CREATE TABLE aep.{} ({})").format(
                sql.Identifier(table), sql.SQL(",").join(definitions)
            )
        )
    for name, body in FUNCTIONS.items():
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS {}"
            ).format(sql.Identifier(name), sql.Literal(body))
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(name))
        )
    for table, triggers in TRIGGERS.items():
        for name, function, mask, deferred, _initial in triggers:
            timing = (
                "AFTER INSERT"
                if deferred
                else "BEFORE TRUNCATE"
                if mask == 34
                else "BEFORE INSERT OR UPDATE OR DELETE"
            )
            connection.execute(
                sql.SQL(
                    "CREATE {}TRIGGER {} {} ON aep.{} {} FOR EACH {} EXECUTE FUNCTION aep.{}()"
                ).format(
                    sql.SQL("CONSTRAINT " if deferred else ""),
                    sql.Identifier(name),
                    sql.SQL(timing),
                    sql.Identifier(table),
                    sql.SQL("DEFERRABLE INITIALLY DEFERRED" if deferred else ""),
                    sql.SQL("STATEMENT" if mask == 34 else "ROW"),
                    sql.Identifier(function),
                )
            )
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
        predicate = sql.SQL(
            "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'')"
        )
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON aep.{} USING ({}) WITH CHECK ({})").format(
                sql.Identifier(table), predicate, predicate
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT, INSERT ON aep.{} TO {}").format(
                sql.Identifier(table), sql.Identifier(runtime)
            )
        )
    connection.execute(
        sql.SQL("GRANT UPDATE(revision) ON aep.artifact_destination_heads TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE INDEX artifact_destination_page ON aep.artifact_destination_heads(tenant_id,application_project_id,page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (59)").format(ledger))
