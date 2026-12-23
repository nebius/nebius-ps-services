"""Immutable originals for fixed non-application domains; no admission grant."""

from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json
from ai_support.local_operators.journal import digest

TABLE = "domain_installation_originals"
GUARD_BODY = """BEGIN
  IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Immutable domain original'; END IF;
  IF NEW.domain NOT IN ('knowledge_db','memory_db')
    OR NEW.domain IS DISTINCT FROM current_database()
    OR NEW.origin->>'domain' IS DISTINCT FROM NEW.domain
    OR NEW.origin->>'format' IS DISTINCT FROM
      ('aep.' || split_part(NEW.domain,'_',1) || '-installation-database-origin.v1')
    OR NEW.origin#>>'{identity,deployment_id}' IS DISTINCT FROM NEW.deployment_id
    OR NEW.origin#>>'{identity,environment_id}' IS DISTINCT FROM NEW.environment_id
    OR NEW.origin#>>'{identity,recovery_generation}' IS DISTINCT FROM NEW.recovery_generation
    OR NEW.pin_record->'installation' IS DISTINCT FROM NEW.origin->'installation'
    OR NEW.pin_record#>'{pin,identity}' IS DISTINCT FROM NEW.origin->'identity'
    OR NEW.pin_record#>>'{pin,profile_sha256}' IS DISTINCT FROM NEW.origin->>'profile_sha256'
  THEN RAISE EXCEPTION 'Invalid domain original'; END IF;
  RETURN NEW;
END;
"""


def _expected(payload):
    origin = payload["origin"]
    identity = origin["identity"]
    origin_raw, pin_raw = canonical_json(origin), canonical_json(payload["pin_record"])
    return (
        True,
        origin["domain"],
        identity["deployment_id"],
        identity["environment_id"],
        identity["recovery_generation"],
        origin,
        origin_raw,
        digest(origin_raw),
        payload["pin_record"],
        pin_raw,
        digest(pin_raw),
    )


def observe_original(connection, payload):
    """Exact complete canonical originals, including the retained journal locator."""
    rows = connection.execute(
        "SELECT singleton,domain,deployment_id,environment_id,recovery_generation,"
        "origin,origin_bytes,origin_sha256,pin_record,pin_record_bytes,pin_record_sha256 "
        "FROM aep.domain_installation_originals"
    ).fetchall()
    if not rows:
        return "absent"
    return "present" if rows == [_expected(payload)] else "unresolved"


def insert_original(connection, payload):
    """Called only after the lifecycle's once-only database dispatch transition."""
    if observe_original(connection, payload) != "absent":
        raise ValueError("domain_installation_original_not_absent")
    row = list(_expected(payload))
    row[5], row[8] = Jsonb(row[5]), Jsonb(row[8])
    connection.execute(
        "INSERT INTO aep.domain_installation_originals "
        "(singleton,domain,deployment_id,environment_id,recovery_generation,origin,"
        "origin_bytes,origin_sha256,pin_record,pin_record_bytes,pin_record_sha256) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        row,
    )
