"""M58: immutable repository drafts, with no source or provider authority."""

from psycopg import sql

SCOPE = [
    (name, "text", False, None)
    for name in ("tenant_id", "application_project_id", "repository_id", "environment_id")
]
COLUMNS = {
    "repository_revisions": [
        *SCOPE,
        ("revision", "bigint", False, None),
        ("configuration_bytes", "bytea", False, None),
        ("configuration_digest", "text", False, None),
        ("connection_id", "text", False, None),
        ("provider_api_connection_id", "text", True, None),
        ("record", "jsonb", False, None),
    ],
    "repository_heads": [
        *SCOPE,
        ("revision", "bigint", False, None),
        ("page_key", "bytea", False, None),
    ],
}
CONSTRAINTS = {
    "repository_revisions": {
        "repository_revision_pk": "PRIMARY KEY (tenant_id, application_project_id, repository_id, revision)",
        "repository_revision_scope": "UNIQUE (tenant_id, application_project_id, repository_id, environment_id, revision)",
        "repository_revision_project": "FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.access_projects(tenant_id, application_project_id)",
        "repository_revision_transport": "FOREIGN KEY (tenant_id, application_project_id, connection_id) REFERENCES aep.credential_connections(tenant_id, application_project_id, connection_id)",
        "repository_revision_provider": "FOREIGN KEY (tenant_id, application_project_id, provider_api_connection_id) REFERENCES aep.credential_connections(tenant_id, application_project_id, connection_id)",
        "repository_revision_number": "CHECK (((revision >= 1) AND (revision <= '9007199254740991'::bigint)))",
        "repository_revision_bytes": "CHECK (((octet_length(configuration_bytes) >= 1) AND (octet_length(configuration_bytes) <= 1048576)))",
        "repository_revision_digest": "CHECK ((configuration_digest = encode(sha256(configuration_bytes), 'hex'::text)))",
    },
    "repository_heads": {
        "repository_head_pk": "PRIMARY KEY (tenant_id, application_project_id, repository_id)",
        "repository_head_revision": "FOREIGN KEY (tenant_id, application_project_id, repository_id, environment_id, revision) REFERENCES aep.repository_revisions(tenant_id, application_project_id, repository_id, environment_id, revision)",
        "repository_head_number": "CHECK (((revision >= 1) AND (revision <= '9007199254740991'::bigint)))",
        "repository_head_page": "CHECK ((page_key = sha256(convert_to(repository_id, 'UTF8'::name))))",
    },
}

FUNCTIONS = {
    "repository_revision_guard": """
DECLARE proposal jsonb; expected jsonb; binding jsonb; transport jsonb; provider jsonb;
  previous aep.repository_heads%ROWTYPE; item jsonb; row_record record; requested text[];
  canonical text; refs text;
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Repository history is immutable';
  END IF;
  proposal := convert_from(NEW.configuration_bytes,'UTF8')::jsonb;
  IF jsonb_typeof(proposal) IS DISTINCT FROM 'object'
    OR NOT (proposal ?& ARRAY['connection_id','provider_api_connection_id','repository_resource_id','allowed_refs'])
    OR proposal - ARRAY['connection_id','provider_api_connection_id','repository_resource_id','allowed_refs'] <> '{}'::jsonb
    OR jsonb_typeof(proposal->'connection_id') IS DISTINCT FROM 'string'
    OR jsonb_typeof(proposal->'repository_resource_id') IS DISTINCT FROM 'string'
    OR jsonb_typeof(proposal->'allowed_refs') IS DISTINCT FROM 'array'
    OR jsonb_typeof(proposal->'provider_api_connection_id') NOT IN ('string','null')
    OR proposal->>'connection_id' IS DISTINCT FROM NEW.connection_id
    OR proposal->>'provider_api_connection_id' IS DISTINCT FROM NEW.provider_api_connection_id THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid repository configuration';
  END IF;
  IF char_length(NEW.connection_id) NOT BETWEEN 1 AND 512
    OR char_length(proposal->>'repository_resource_id') NOT BETWEEN 1 AND 512
    OR (NEW.provider_api_connection_id IS NOT NULL AND char_length(NEW.provider_api_connection_id) NOT BETWEEN 1 AND 512)
    OR jsonb_array_length(proposal->'allowed_refs') NOT BETWEEN 1 AND 100 THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid repository bounds';
  END IF;
  FOR item IN SELECT value FROM jsonb_array_elements(proposal->'allowed_refs') LOOP
    IF jsonb_typeof(item) IS DISTINCT FROM 'string' OR char_length(item#>>'{}') NOT BETWEEN 1 AND 512 THEN
      RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid repository reference';
    END IF;
  END LOOP;
  IF (SELECT count(DISTINCT value) FROM jsonb_array_elements(proposal->'allowed_refs')) <> jsonb_array_length(proposal->'allowed_refs') THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Duplicate repository reference';
  END IF;
  SELECT '[' || string_agg(to_json(value#>>'{}')::text,',' ORDER BY ordinal) || ']'
    INTO refs FROM jsonb_array_elements(proposal->'allowed_refs') WITH ORDINALITY AS entries(value,ordinal);
  canonical := '{"allowed_refs":' || refs || ',"connection_id":' || to_json(NEW.connection_id)::text ||
    ',"provider_api_connection_id":' || coalesce(to_json(NEW.provider_api_connection_id)::text,'null') ||
    ',"repository_resource_id":' || to_json(proposal->>'repository_resource_id')::text || '}';
  IF convert_to(canonical,'UTF8') IS DISTINCT FROM NEW.configuration_bytes THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Repository configuration is not canonical';
  END IF;
  IF EXISTS (SELECT 1 FROM unnest(ARRAY[NEW.tenant_id,NEW.application_project_id,NEW.repository_id,NEW.environment_id]) AS ident
    WHERE char_length(ident) NOT BETWEEN 1 AND 512) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid repository identity';
  END IF;
  SELECT * INTO previous FROM aep.repository_heads
    WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
      AND repository_id=NEW.repository_id FOR UPDATE;
  IF (FOUND AND (NEW.revision<>previous.revision+1 OR NEW.environment_id<>previous.environment_id))
    OR (NOT FOUND AND NEW.revision<>1) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid repository successor';
  END IF;
  requested := array_remove(ARRAY[NEW.connection_id,NEW.provider_api_connection_id],NULL);
  FOR row_record IN SELECT connection_id,environment_id,record FROM aep.credential_connections
      WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
        AND connection_id=ANY(requested) ORDER BY connection_id FOR UPDATE LOOP
    binding := row_record.record;
    IF binding->>'tenant_id' IS DISTINCT FROM NEW.tenant_id
      OR binding->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
      OR binding->>'environment_id' IS DISTINCT FROM NEW.environment_id
      OR row_record.environment_id IS DISTINCT FROM NEW.environment_id
      OR binding->>'connection_id' IS DISTINCT FROM row_record.connection_id
      OR binding->>'owner_scope' IS DISTINCT FROM 'project'
      OR binding->>'state' IS DISTINCT FROM 'reserved' THEN
      RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid repository connection';
    END IF;
    IF row_record.connection_id=NEW.connection_id THEN transport:=binding; END IF;
    IF row_record.connection_id=NEW.provider_api_connection_id THEN provider:=binding; END IF;
  END LOOP;
  IF transport#>>'{target,kind}' IS DISTINCT FROM 'git'
    OR (NEW.provider_api_connection_id IS NOT NULL AND provider#>>'{target,kind}' IS DISTINCT FROM 'provider_api')
    OR EXISTS (SELECT 1 FROM aep.connection_disconnections WHERE tenant_id=NEW.tenant_id
      AND application_project_id=NEW.application_project_id AND connection_id=ANY(requested)) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Repository connection is unavailable';
  END IF;
  expected := proposal || jsonb_build_object('tenant_id',NEW.tenant_id,
    'application_project_id',NEW.application_project_id,'environment_id',NEW.environment_id,
    'repository_id',NEW.repository_id,'revision',NEW.revision,
    'configuration_digest',NEW.configuration_digest,'state','draft','configuration_review_evidence_ref',NULL);
  IF NEW.record IS DISTINCT FROM expected THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid repository projection';
  END IF;
  RETURN NEW;
END
""",
    "repository_head_guard": """
BEGIN
  IF TG_OP NOT IN ('INSERT','UPDATE') OR (TG_OP='INSERT' AND NEW.revision<>1) OR
    (TG_OP='UPDATE' AND ((to_jsonb(NEW)-'revision') IS DISTINCT FROM (to_jsonb(OLD)-'revision')
      OR NEW.revision<>OLD.revision+1)) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid repository head';
  END IF;
  RETURN NEW;
END
""",
    "repository_committed_guard": """
BEGIN
  IF NOT EXISTS (SELECT 1 FROM aep.repository_heads WHERE tenant_id=NEW.tenant_id
    AND application_project_id=NEW.application_project_id AND repository_id=NEW.repository_id
    AND environment_id=NEW.environment_id AND revision>=NEW.revision) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Repository revision has no committed head';
  END IF;
  RETURN NULL;
END
""",
    "repository_truncate_guard": """
BEGIN
  RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Repository history is immutable';
END
""",
}
TRIGGERS = {
    "repository_revisions": [
        ("repository_revision_guard", "repository_revision_guard", 31, False, False),
        ("repository_revision_committed", "repository_committed_guard", 5, True, True),
        ("repository_revision_truncate", "repository_truncate_guard", 34, False, False),
    ],
    "repository_heads": [
        ("repository_head_guard", "repository_head_guard", 31, False, False),
        ("repository_head_truncate", "repository_truncate_guard", 34, False, False),
    ],
}


def migrate_repository_bindings(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=58").format(ledger)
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
        sql.SQL("GRANT UPDATE(revision) ON aep.repository_heads TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE INDEX repository_page ON aep.repository_heads(tenant_id,application_project_id,page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (58)").format(ledger))
