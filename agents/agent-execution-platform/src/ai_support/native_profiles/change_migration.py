"""M60: protected immutable native-only configuration draft history."""

from psycopg import sql

MAX_BYTES = 1048576
METADATA_BYTES = 16384
MAX_REVISION = 9007199254740991
CREATE = "private.configuration_change.create"
REVISE = "private.configuration_change.revise"
SCOPE = ("tenant_id", "application_project_id", "deployment_id", "environment_id")
IDENTITY = (*SCOPE, "change_id")
HEAD = "project_configuration_change_heads"
HISTORY = "project_configuration_change_revisions"
SCOPED = ", ".join(IDENTITY)
COLUMNS = {
    HISTORY: [
        *((name, "text", False, None) for name in IDENTITY),
        ("revision", "bigint", False, None),
        *(
            (name, "text", False, None)
            for name in (
                "principal_id",
                "operation",
                "request_sha256",
                "retry_key_sha256",
            )
        ),
        ("desired_generation", "bigint", False, None),
        ("head_revision", "bigint", False, None),
        *(
            (name, "text", False, None)
            for name in (
                "import_receipt_sha256",
                "base_configuration_digest",
                "created_at",
                "updated_at",
            )
        ),
        ("metadata", "jsonb", False, None),
        ("metadata_bytes", "bytea", False, None),
        ("metadata_sha256", "text", False, None),
        ("intent_bytes", "bytea", False, None),
        ("candidate_digest", "text", False, None),
        ("payload_bytes", "bytea", False, None),
        ("configuration_digest", "text", False, None),
    ],
    HEAD: [
        *((name, "text", False, None) for name in IDENTITY),
        ("revision", "bigint", False, None),
        ("created_at", "text", False, None),
    ],
}
CONSTRAINTS = {
    HISTORY: {
        "configuration_change_revision_pk": "PRIMARY KEY (tenant_id, application_project_id, change_id, revision)",
        "configuration_change_revision_scope": f"UNIQUE ({SCOPED}, revision)",
        "configuration_change_project": "FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.access_projects(tenant_id, application_project_id)",
        "configuration_change_import": "FOREIGN KEY (deployment_id, environment_id, desired_generation) REFERENCES aep.configuration_publication_imports(deployment_id, environment_id, generation)",
    },
    HEAD: {
        "configuration_change_head_pk": "PRIMARY KEY (tenant_id, application_project_id, change_id)",
        "configuration_change_head_revision": f"FOREIGN KEY ({SCOPED}, revision) REFERENCES aep.{HISTORY}({SCOPED}, revision)",
    },
}
for table, prefix in (
    (HISTORY, "configuration_change_revision"),
    (HEAD, "configuration_change_head"),
):
    for name in IDENTITY:
        CONSTRAINTS[table][prefix + "_" + name] = (
            f"CHECK (((char_length({name}) >= 1) AND (char_length({name}) <= 512)))"
        )
    CONSTRAINTS[table][prefix + "_id"] = "CHECK ((change_id ~ '^[a-f0-9]{32}$'::text))"
    for name in (
        ("revision", "desired_generation", "head_revision") if table == HISTORY else ("revision",)
    ):
        CONSTRAINTS[table][prefix + "_" + name] = (
            f"CHECK ((({name} >= 1) AND ({name} <= '9007199254740991'::bigint)))"
        )
    for name in ("created_at", "updated_at") if table == HISTORY else ("created_at",):
        CONSTRAINTS[table][prefix + "_" + name] = (
            f"CHECK (({name} ~ '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}T[0-9]{{2}}:[0-9]{{2}}:[0-9]{{2}}[.][0-9]{{6}}Z$'::text))"
        )
for name, limit in (
    ("metadata_bytes", METADATA_BYTES),
    ("intent_bytes", MAX_BYTES),
    ("payload_bytes", MAX_BYTES),
):
    CONSTRAINTS[HISTORY]["configuration_change_" + name] = (
        f"CHECK (((octet_length({name}) >= 1) AND (octet_length({name}) <= {limit})))"
    )
for digest, source in (
    ("metadata_sha256", "metadata_bytes"),
    ("candidate_digest", "intent_bytes"),
    ("configuration_digest", "payload_bytes"),
):
    CONSTRAINTS[HISTORY]["configuration_change_" + digest] = (
        f"CHECK (({digest} = encode(sha256({source}), 'hex'::text)))"
    )
for name in (
    "request_sha256",
    "retry_key_sha256",
    "import_receipt_sha256",
    "base_configuration_digest",
):
    CONSTRAINTS[HISTORY]["configuration_change_" + name] = (
        f"CHECK (({name} ~ '^[a-f0-9]{{64}}$'::text))"
    )
CONSTRAINTS[HISTORY]["configuration_change_principal"] = (
    "CHECK (((char_length(principal_id) >= 1) AND (char_length(principal_id) <= 512)))"
)

FUNCTIONS = {
    "configuration_change_revision_guard": """
DECLARE previous aep.project_configuration_change_heads%ROWTYPE; imported record;
  proposal jsonb; rendered jsonb; expected jsonb; prior_revision bigint;
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Configuration change history is immutable';
  END IF;
  IF (NEW.revision=1 AND NEW.operation<>'private.configuration_change.create')
    OR (NEW.revision>1 AND NEW.operation<>'private.configuration_change.revise') THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid configuration change operation';
  END IF;
  IF NOT isfinite(NEW.created_at::timestamptz) OR NOT isfinite(NEW.updated_at::timestamptz)
    OR to_char(NEW.created_at::timestamptz AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')<>NEW.created_at
    OR to_char(NEW.updated_at::timestamptz AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')<>NEW.updated_at THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid configuration change timestamp';
  END IF;
  SELECT * INTO previous FROM aep.project_configuration_change_heads
    WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
      AND change_id=NEW.change_id FOR UPDATE;
  IF (FOUND AND (NEW.revision<>previous.revision+1 OR NEW.deployment_id<>previous.deployment_id
      OR NEW.environment_id<>previous.environment_id OR NEW.created_at<>previous.created_at))
    OR (NOT FOUND AND (NEW.revision<>1 OR NEW.created_at<>NEW.updated_at)) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid configuration change successor';
  END IF;
  prior_revision := CASE WHEN NEW.revision=1 THEN NULL ELSE NEW.revision-1 END;
  expected := jsonb_build_object('version',1,'scope',jsonb_build_object(
    'tenant_id',NEW.tenant_id,'application_project_id',NEW.application_project_id,
    'deployment_id',NEW.deployment_id,'environment_id',NEW.environment_id),
    'change_id',NEW.change_id,'revision',NEW.revision,'prior_revision',prior_revision,
    'operation',NEW.operation,'principal_id',NEW.principal_id,'request_sha256',NEW.request_sha256,
    'retry_key_sha256',NEW.retry_key_sha256,'desired_generation',NEW.desired_generation,
    'head_revision',NEW.head_revision,'import_receipt_sha256',NEW.import_receipt_sha256,
    'base_configuration_digest',NEW.base_configuration_digest,'candidate_digest',NEW.candidate_digest,
    'configuration_digest',NEW.configuration_digest,'created_at',NEW.created_at,
    'updated_at',NEW.updated_at,'status','draft','review_request_ref',NULL);
  IF NEW.metadata IS DISTINCT FROM expected
    OR convert_from(NEW.metadata_bytes,'UTF8')::jsonb IS DISTINCT FROM expected THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid configuration change metadata';
  END IF;
  proposal := convert_from(NEW.intent_bytes,'UTF8')::jsonb;
  rendered := convert_from(NEW.payload_bytes,'UTF8')::jsonb;
  SELECT record,record_sha256,configuration_digest INTO imported
    FROM aep.configuration_publication_imports
    WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id
      AND generation=NEW.desired_generation;
  IF NOT FOUND OR imported.record_sha256 IS DISTINCT FROM NEW.import_receipt_sha256
    OR imported.record_sha256 IS DISTINCT FROM encode(sha256(imported.record),'hex')
    OR imported.configuration_digest IS DISTINCT FROM NEW.base_configuration_digest THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid configuration change import';
  END IF;
  expected := convert_from(imported.record,'UTF8')::jsonb;
  IF jsonb_typeof(proposal) IS DISTINCT FROM 'object'
    OR proposal->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
    OR proposal->>'environment_id' IS DISTINCT FROM NEW.environment_id
    OR expected->>'deployment_id' IS DISTINCT FROM NEW.deployment_id
    OR expected->>'environment_id' IS DISTINCT FROM NEW.environment_id
    OR expected#>'{desired_revision,generation}' IS DISTINCT FROM to_jsonb(NEW.desired_generation)
    OR expected#>>'{desired_revision,environment_id}' IS DISTINCT FROM NEW.environment_id
    OR expected#>>'{desired_revision,configuration_digest}' IS DISTINCT FROM NEW.base_configuration_digest
    OR proposal->>'repository_binding_id' IS DISTINCT FROM expected#>>'{desired_revision,repository_binding_id}'
    OR proposal->>'base_commit_sha' IS DISTINCT FROM expected#>>'{desired_revision,commit_sha}'
    OR proposal->>'release_manifest_digest' IS DISTINCT FROM expected->>'release_manifest_digest'
    OR rendered#>>'{metadata,name}' IS DISTINCT FROM NEW.deployment_id THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid configuration change lineage';
  END IF;
  RETURN NEW;
END
""",
    "configuration_change_head_guard": """
BEGIN
  IF TG_OP NOT IN ('INSERT','UPDATE') OR (TG_OP='INSERT' AND NEW.revision<>1)
    OR (TG_OP='UPDATE' AND ((to_jsonb(NEW)-'revision') IS DISTINCT FROM (to_jsonb(OLD)-'revision')
      OR NEW.revision<>OLD.revision+1)) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid configuration change head';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM aep.project_configuration_change_revisions r
      WHERE r.tenant_id=NEW.tenant_id AND r.application_project_id=NEW.application_project_id
      AND r.deployment_id=NEW.deployment_id AND r.environment_id=NEW.environment_id
      AND r.change_id=NEW.change_id AND r.revision=NEW.revision AND r.created_at=NEW.created_at) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid configuration change head identity';
  END IF;
  RETURN NEW;
END
""",
    "configuration_change_committed_guard": """
BEGIN
  IF NOT EXISTS (SELECT 1 FROM aep.project_configuration_change_heads
    WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
      AND deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id
      AND change_id=NEW.change_id AND revision>=NEW.revision AND created_at=NEW.created_at) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Configuration change revision has no committed head';
  END IF;
  RETURN NULL;
END
""",
    "configuration_change_truncate_guard": """
BEGIN
  RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Configuration change history is immutable';
END
""",
}
TRIGGERS = {
    HISTORY: [
        (
            "configuration_change_revision_guard",
            "configuration_change_revision_guard",
            31,
            False,
            False,
        ),
        ("configuration_change_committed", "configuration_change_committed_guard", 5, True, True),
        (
            "configuration_change_revision_truncate",
            "configuration_change_truncate_guard",
            34,
            False,
            False,
        ),
    ],
    HEAD: [
        ("configuration_change_head_guard", "configuration_change_head_guard", 31, False, False),
        (
            "configuration_change_head_truncate",
            "configuration_change_truncate_guard",
            34,
            False,
            False,
        ),
    ],
}


def migrate_configuration_changes(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=60").format(ledger)
    ).fetchone():
        return
    if connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall() != [(number,) for number in range(1, 60)]:
        raise ValueError("Configuration change migration prerequisites unavailable")
    for table, columns in COLUMNS.items():
        definitions = [
            sql.SQL("{} {}{}").format(
                sql.Identifier(name), sql.SQL(kind), sql.SQL("" if nullable else " NOT NULL")
            )
            for name, kind, nullable, _ in columns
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
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC, {}").format(
                sql.Identifier(name), sql.Identifier(runtime)
            )
        )
    for table, triggers in TRIGGERS.items():
        for name, function, mask, deferred, _ in triggers:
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
            sql.SQL("REVOKE ALL ON aep.{} FROM PUBLIC, {}").format(
                sql.Identifier(table), sql.Identifier(runtime)
            )
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (60)").format(ledger))
