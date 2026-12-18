"""Fixed guard ordering. Nested SQL asserts existing admission; it never acquires it."""

from ai_support.contracts import canonical_json

from .enrollment_records import DOMAINS, closed, require, text

LOCK_NAME = "aep.domain.enrollment.v1"
# PostgreSQL 18 pg_locks represents a bigint advisory key as high/low unsigned
# halves and objsubid=1. Database and backend are mandatory: keys are not global.
HELD_SQL = """
SELECT EXISTS (
 SELECT 1 FROM pg_catalog.pg_locks
 WHERE locktype='advisory' AND pid=pg_catalog.pg_backend_pid()
 AND database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database())
 AND mode='ExclusiveLock' AND granted AND objsubid=1
 AND ((classid::bigint << 32) | objid::bigint)=pg_catalog.hashtextextended(%s,0)
)
"""

ASSERT_BODY = """
BEGIN
 IF NOT EXISTS (
  SELECT 1 FROM pg_catalog.pg_locks
  WHERE locktype='advisory' AND pid=pg_catalog.pg_backend_pid()
  AND database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database())
  AND mode='ExclusiveLock' AND granted AND objsubid=1
  AND ((classid::bigint << 32) | objid::bigint)=pg_catalog.hashtextextended('aep.domain.enrollment.v1',0)
 ) THEN RAISE EXCEPTION 'domain_enrollment_guard_missing'; END IF;
END;
"""

TRIGGER_BODY = """
BEGIN
 PERFORM aep.enrollment_assert_guard();
 RETURN NULL;
END;
"""


def _source_names(domain):
    """Fixed inherited source descriptors; no caller relation list or discovery."""
    require(type(domain) is str and domain in DOMAINS)
    application_sources = (
        "aep.budget_allocations",
        "aep.budget_envelopes",
        "aep.budget_intents",
        "aep.budget_operations",
        "aep.budget_projects",
        "aep.budget_requests",
        "aep.configuration_pending_publications",
        "aep.configuration_publication_activations",
        "aep.configuration_publication_heads",
        "aep.configuration_publication_imports",
        "aep.configuration_verification_budgets",
        "aep.configuration_verification_completions",
        "aep.configuration_verification_grants",
        "aep.configuration_verification_plans",
        "aep.resource_journal",
        "aep.resource_outbox",
        "aep.resource_pools",
        "aep.resource_project_allocations",
        "aep.resource_release_evidence",
        "aep.resource_reservations",
        "aep.resource_tenant_allocations",
        "aep.resource_vectors",
        "aep.tenant_budget_policies",
    )
    if domain == "application_db":
        return application_sources
    return (
        "aep.domain_records",
        *(name for name in application_sources if name.startswith("aep.budget_")),
    )


def _enter(connection, domain, identity):
    """Private original-owner transaction prologue, before source/head locks.

    This helper is not custody authentication. Its sole caller must verify the
    concrete owner, original schema and connection before invoking it. A direct
    statement cannot obtain a missing guard inside its row/statement trigger.
    """
    identity = closed(identity, ("deployment_id", "environment_id", "recovery_generation"))
    for value in identity.values():
        text(value)
    sources = (
        *_source_names(domain),
        "aep.domain_enrollment_head",
        "aep.domain_enrollment_operations",
        "aep.domain_enrollment_tail",
    )
    require(connection.execute("SELECT current_database()").fetchone() == (domain,))
    require(
        connection.execute(
            "SELECT count(*) FROM pg_catalog.pg_locks WHERE pid=pg_catalog.pg_backend_pid() "
            "AND granted AND locktype='relation' AND relation=ANY("
            "SELECT pg_catalog.to_regclass(name)::oid FROM unnest(%s::text[]) name)",
            (list(sources),),
        ).fetchone()
        == (0,),
        "domain_enrollment_guard_order",
    )
    outer = canonical_json(
        ["aep.lifecycle", identity["deployment_id"], identity["environment_id"]]
    ).decode()
    connection.execute(
        "SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(%s,0))", (outer,)
    )
    connection.execute(
        "SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(%s,0))", (LOCK_NAME,)
    )
    require(
        connection.execute(HELD_SQL, (outer,)).fetchone() == (True,),
        "domain_enrollment_guard_missing",
    )
    require(
        connection.execute(HELD_SQL, (LOCK_NAME,)).fetchone() == (True,),
        "domain_enrollment_guard_missing",
    )
    # Identifiers are exclusively source-owned constants from the fixed catalog.
    for relation in _source_names(domain):
        connection.execute(f"LOCK TABLE {relation} IN SHARE MODE")


def _assert_held(connection):
    require(
        connection.execute(HELD_SQL, (LOCK_NAME,)).fetchone() == (True,),
        "domain_enrollment_guard_missing",
    )
