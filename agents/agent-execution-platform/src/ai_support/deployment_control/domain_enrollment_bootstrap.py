"""Private application bootstrap under the live source and policy owners."""

from ai_support.domain_budgets.enrollment_records import require

from .c10_source_delta import _assert_change
from .c10_source_footprint import _NAMES, _VISIBLE_SQL, _verify_scan

_RELATIONS = (
    *_NAMES,
    "aep.domain_enrollment_head",
    "aep.domain_enrollment_operations",
    "aep.domain_enrollment_tail",
)


def _empty_application(owner, lease, authority, change):
    """Select only the verified empty case. Populated inventory still needs its import."""
    _assert_change(owner, lease, change)
    authority.recheck()
    change.authority.recheck()
    require(
        owner._lineage.originals.profile.domain == "application_db"
        and authority._owner is owner
        and change.authority._owner is owner
        and change.authority.record.canonical_bytes == authority.record.canonical_bytes,
        "domain_enrollment_scope",
    )
    _verify_scan(change.before)
    stored = change.stored
    require(
        stored.head is None and stored.operations == () and stored.tails == (),
        "domain_enrollment_conflict",
    )
    # Check the effective role, including forced RLS. A singleton lookup alone
    # cannot establish physical absence of all enrollment metadata.
    observed = change.connection.execute(
        f"SELECT count(DISTINCT c.oid) FILTER (WHERE {_VISIBLE_SQL}), "
        "NOT EXISTS (SELECT FROM aep.domain_enrollment_head) "
        "AND NOT EXISTS (SELECT FROM aep.domain_enrollment_operations) "
        "AND NOT EXISTS (SELECT FROM aep.domain_enrollment_tail) "
        "FROM pg_catalog.pg_class c WHERE c.oid=ANY("
        "SELECT pg_catalog.to_regclass(name)::oid FROM pg_catalog.unnest(%s::text[]) name)",
        (list(_RELATIONS),),
    ).fetchone()
    require(len(_RELATIONS) == 33 and observed == (33, True), "domain_enrollment_inventory_changed")
    owner._inventory_policy.recheck(owner, authority)
    _assert_change(owner, lease, change)
    return not any(count for _, count in change.before.row_counts)
