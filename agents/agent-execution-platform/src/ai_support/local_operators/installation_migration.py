"""Migration 53: immutable original provenance on the existing platform anchor."""

from psycopg import sql


def migrate_original_database(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=53").format(ledger)
    ).fetchone():
        return
    for version in (28, 52):
        if not connection.execute(
            sql.SQL("SELECT version FROM {} WHERE version=%s").format(ledger), (version,)
        ).fetchone():
            raise ValueError("Original database initialization requires migrations 28 and 52")
    connection.execute("ALTER TABLE aep.local_platforms ADD COLUMN original_installation jsonb")
    connection.execute(r"""CREATE FUNCTION aep.local_original_origin(v jsonb, d text, e text, g text)
      RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
      SELECT (jsonb_typeof(v)='object' AND octet_length(v::text)<=32768
        AND v ?& ARRAY['format','original_authority_sha256','journal_authority_sha256','database_authority_sha256','identity','operation_id','profile_sha256','binding_sha256','target','original_target','installation']
        AND v-ARRAY['format','original_authority_sha256','journal_authority_sha256','database_authority_sha256','identity','operation_id','profile_sha256','binding_sha256','target','original_target','installation']='{}'::jsonb
        AND v->>'format'='aep.installation-database-origin.v1'
        AND v->'identity'=jsonb_build_object('deployment_id',d,'environment_id',e,'recovery_generation',g)
        AND jsonb_typeof(v->'operation_id')='string' AND length(v->>'operation_id') BETWEEN 1 AND 512
        AND jsonb_typeof(v->'original_authority_sha256')='string' AND v->>'original_authority_sha256' ~ '^[a-f0-9]{64}$'
        AND jsonb_typeof(v->'journal_authority_sha256')='string' AND v->>'journal_authority_sha256' ~ '^[a-f0-9]{64}$'
        AND jsonb_typeof(v->'database_authority_sha256')='string' AND v->>'database_authority_sha256' ~ '^[a-f0-9]{64}$'
        AND jsonb_typeof(v->'profile_sha256')='string' AND v->>'profile_sha256' ~ '^[a-f0-9]{64}$'
        AND jsonb_typeof(v->'binding_sha256')='string' AND v->>'binding_sha256' ~ '^[a-f0-9]{64}$'
        AND jsonb_typeof(v->'target')='object'
        AND v->'target' ?& ARRAY['hostname','port','ca_sha256']
        AND (v->'target')-ARRAY['hostname','port','ca_sha256']='{}'::jsonb
        AND jsonb_typeof(v->'target'->'hostname')='string'
        AND length(v->'target'->>'hostname') BETWEEN 1 AND 253
        AND v->'target'->>'hostname' ~ '^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$'
        AND v->'target'->>'hostname' !~ '^[0-9.]+$'
        AND v->'target'->>'hostname' !~ '^(0[xX][0-9a-fA-F]+|[0-9]+)(\.(0[xX][0-9a-fA-F]+|[0-9]+)){0,3}$'
        AND jsonb_typeof(v->'target'->'port')='number'
        AND (v->'target'->'port')::text ~ '^[1-9][0-9]*$'
        AND (v->'target'->>'port')::numeric BETWEEN 1 AND 65535
        AND jsonb_typeof(v->'target'->'ca_sha256')='string' AND v->'target'->>'ca_sha256' ~ '^[a-f0-9]{64}$'
        AND jsonb_typeof(v->'original_target')='object'
        AND v->'original_target' ?& ARRAY['api_origin','ca_sha256','cluster_namespace','control_namespace']
        AND (v->'original_target')-ARRAY['api_origin','ca_sha256','cluster_namespace','control_namespace']='{}'::jsonb
        AND jsonb_typeof(v->'original_target'->'api_origin')='string'
        AND length(v->'original_target'->>'api_origin') BETWEEN 1 AND 2048
        AND jsonb_typeof(v->'original_target'->'ca_sha256')='string' AND v->'original_target'->>'ca_sha256' ~ '^[a-f0-9]{64}$'
        AND jsonb_typeof(v->'original_target'->'cluster_namespace')='object'
        AND v->'original_target'->'cluster_namespace' ?& ARRAY['name','uid']
        AND (v->'original_target'->'cluster_namespace')-ARRAY['name','uid']='{}'::jsonb
        AND v->'original_target'->'cluster_namespace'->>'name'='kube-system'
        AND jsonb_typeof(v->'original_target'->'cluster_namespace'->'uid')='string'
        AND v->'original_target'->'cluster_namespace'->>'uid' ~ '^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$'
        AND jsonb_typeof(v->'original_target'->'control_namespace')='object'
        AND v->'original_target'->'control_namespace' ?& ARRAY['name','uid']
        AND (v->'original_target'->'control_namespace')-ARRAY['name','uid']='{}'::jsonb
        AND jsonb_typeof(v->'original_target'->'control_namespace'->'name')='string'
        AND v->'original_target'->'control_namespace'->>'name' ~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$'
        AND jsonb_typeof(v->'original_target'->'control_namespace'->'uid')='string'
        AND v->'original_target'->'control_namespace'->>'uid' ~ '^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$'
        AND v->'original_target'->'cluster_namespace'->'name'<>v->'original_target'->'control_namespace'->'name'
        AND v->'original_target'->'cluster_namespace'->'uid'<>v->'original_target'->'control_namespace'->'uid'
        AND jsonb_typeof(v->'installation')='object'
        AND v->'installation' ?& ARRAY['format','identity','kubernetes_api_origin','namespace','pin_uid','pin_sha256','genesis_head']
        AND (v->'installation')-ARRAY['format','identity','kubernetes_api_origin','namespace','pin_uid','pin_sha256','genesis_head']='{}'::jsonb
        AND v->'installation'->>'format'='aep.local-journal-installation.v1'
        AND v->'installation'->'identity'=v->'identity'
        AND v->'installation'->'kubernetes_api_origin'=v->'original_target'->'api_origin'
        AND v->'installation'->'namespace'=v->'original_target'->'control_namespace'->'name'
        AND jsonb_typeof(v->'installation'->'pin_uid')='string'
        AND length(v->'installation'->>'pin_uid') BETWEEN 1 AND 512
        AND jsonb_typeof(v->'installation'->'pin_sha256')='string' AND v->'installation'->>'pin_sha256' ~ '^[a-f0-9]{64}$'
        AND aep.local_journal_object_version(v->'installation'->'genesis_head',v->'installation'->'genesis_head'->>'key')
      ) IS TRUE $$""")
    connection.execute("""CREATE FUNCTION aep.local_original_guard() RETURNS trigger
      LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
      DECLARE origin jsonb;
      BEGIN
        IF TG_TABLE_NAME='local_platforms' THEN
          IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Immutable original platform'; END IF;
          IF TG_OP='UPDATE' THEN
            IF NEW.original_installation IS DISTINCT FROM OLD.original_installation THEN
              RAISE EXCEPTION 'Immutable original provenance';
            END IF;
          ELSIF NEW.original_installation IS NOT NULL THEN
            IF aep.local_original_origin(NEW.original_installation,NEW.deployment_id,NEW.environment_id,NEW.recovery_generation) IS NOT TRUE
              OR NEW.completed_enrollment IS DISTINCT FROM false OR NEW.epoch IS DISTINCT FROM 0
              OR NEW.sequence IS DISTINCT FROM 0 OR NEW.head_sha256 IS DISTINCT FROM repeat('0',64) THEN
              RAISE EXCEPTION 'Invalid original platform';
            END IF;
          END IF;
        ELSE
          SELECT original_installation INTO origin FROM aep.local_platforms
            WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id;
          IF origin IS NOT NULL AND (
            NEW.record->'installation' IS DISTINCT FROM origin->'installation'
            OR NEW.record->'pin'->'profile_sha256' IS DISTINCT FROM origin->'profile_sha256'
            OR NEW.record->'pin'->'identity' IS DISTINCT FROM origin->'identity') THEN
            RAISE EXCEPTION 'Different original journal attachment';
          END IF;
        END IF;
        RETURN NEW;
      END $$""")
    connection.execute("""CREATE TRIGGER original_installation BEFORE INSERT OR UPDATE OR DELETE
      ON aep.local_platforms FOR EACH ROW EXECUTE FUNCTION aep.local_original_guard()""")
    connection.execute("""CREATE TRIGGER original_installation BEFORE INSERT ON aep.local_journal_pins
      FOR EACH ROW EXECUTE FUNCTION aep.local_original_guard()""")
    for function in ("local_original_origin(jsonb,text,text,text)", "local_original_guard()"):
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{} FROM PUBLIC").format(sql.SQL(function))
        )
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION aep.{} TO {}").format(
                sql.SQL(function), sql.Identifier(runtime)
            )
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(53)").format(ledger))
