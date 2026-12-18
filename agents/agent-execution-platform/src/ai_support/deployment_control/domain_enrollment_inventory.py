"""Actual original-owned historical inventory; missing domain visibility refuses."""

from dataclasses import dataclass

from ai_support.contracts import canonical_json
from ai_support.domain_budgets.enrollment_records import (
    MAX_BYTES,
    MAX_ROWS,
    closed,
    decode,
    digest,
    encode,
    natural,
    require,
    sha,
)

from . import budget_allocation_inventory as historical
from .domain_enrollment_authority import _EnrollmentAuthority, _original_owner

_NONAPPLICATION_TABLES = (
    historical._Table(
        "aep.domain_records",
        ("tenant_id", "application_project_id", "record_id"),
        (
            historical._Column("tenant_id", "text", False),
            historical._Column("application_project_id", "text", False),
            historical._Column("record_id", "text", False),
            historical._Column("record", "jsonb", False),
        ),
        "allocation_inventory_original",
    ),
    *(table for table in historical._TABLES if table.name.startswith("aep.budget_")),
)
_NONAPPLICATION_NAMES = tuple(table.name for table in _NONAPPLICATION_TABLES)


@dataclass(frozen=True, slots=True, repr=False)
class EnrollmentInventoryObservation:
    """Detached historical diagnostic, never complete current enrollment authority."""

    canonical_bytes: bytes

    def __post_init__(self):
        value = closed(
            decode(self.canonical_bytes),
            (
                "schema_version",
                "domain",
                "authority_sha256",
                "source_sha256",
                "row_counts",
                "source_bytes",
                "completion_reserved_bytes",
                "qualified_for_runtime",
            ),
        )
        require(
            type(value["schema_version"]) is int
            and value["schema_version"] == 1
            and value["domain"] in ("application_db", "knowledge_db", "memory_db")
            and value["qualified_for_runtime"] is False
        )
        sha(value["authority_sha256"])
        sha(value["source_sha256"])
        names = historical._NAMES if value["domain"] == "application_db" else _NONAPPLICATION_NAMES
        counts = closed(value["row_counts"], names)
        require(sum(natural(count, MAX_ROWS) for count in counts.values()) <= MAX_ROWS)
        natural(value["source_bytes"], MAX_BYTES)
        natural(value["completion_reserved_bytes"], MAX_BYTES)

    @property
    def record(self):
        return decode(self.canonical_bytes)


def _capture(owner, authority):
    """Capture fixed sources under original custody; no caller inventory is accepted."""
    _original_owner(owner)
    require(
        type(authority) is _EnrollmentAuthority and authority._owner is owner,
        "domain_enrollment_owner_unavailable",
    )
    authority.recheck()
    connection = owner._opened_connection
    require(owner._inventory_connection is connection, "domain_enrollment_owner_unavailable")
    domain = owner._lineage.originals.profile.domain
    if domain != "application_db":
        return _capture_nonapplication(owner, authority)
    from ai_support.contracts import strict_json

    from .configuration_publication import _import
    from .installation_database_io import validate_payload

    payload = validate_payload(strict_json(owner._lineage.payload_raw))
    historical._verify_catalog(connection, payload, owner._local)
    tables, counts, metadata, total = [], {}, {}, 0
    for table in historical._TABLES:
        owner._local()
        rows, content, details = historical._scan(
            connection,
            table,
            remaining_rows=MAX_ROWS - sum(counts.values()),
            remaining_bytes=MAX_BYTES - total,
            check=owner._local,
        )
        tables.append(rows)
        counts[table.name] = len(rows["rows"])
        metadata[table.name] = details
        total += content
    purpose = authority.record.record
    deployment = purpose["identity"]["deployment_id"]
    source, completion, _maxima, grants = historical._accounting(
        connection, deployment, owner._local
    )
    require(
        not historical._classification(metadata, deployment, grants),
        "domain_enrollment_unsupported_originals",
    )
    # The retained import loader authenticates actual producer bytes and signed
    # policy joins; merely equal purpose/global-policy digest strings do not suffice.
    selected = False
    for row in metadata["aep.configuration_publication_imports"]:
        owner._local()
        require(row["deployment_id"] == deployment, "domain_enrollment_scope")
        imported, loader = _import(
            connection, deployment, row["environment_id"], int(row["generation"])
        )
        require(
            imported.digest == row["record_sha256"]
            and digest(loader.transport_bytes) == row["original_inputs_sha256"],
            "domain_enrollment_original_unavailable",
        )
        historical._import_purpose(imported, loader, purpose)
        selected |= row["environment_id"] == purpose["identity"]["environment_id"]
    require(selected, "domain_enrollment_policy_original_unavailable")
    inventory = encode(
        {"domain": domain, "authority_sha256": authority.record.digest, "tables": tables}, MAX_BYTES
    )
    authority.recheck()
    return EnrollmentInventoryObservation(
        canonical_json(
            {
                "schema_version": 1,
                "domain": domain,
                "authority_sha256": authority.record.digest,
                "source_sha256": digest(inventory),
                "row_counts": counts,
                "source_bytes": max(total, source),
                "completion_reserved_bytes": completion,
                "qualified_for_runtime": False,
            }
        )
    )


def _capture_nonapplication(owner, authority):
    """Observe the complete M3 source set; only genuinely empty sources are supported."""
    from ai_support.contracts import strict_json
    from ai_support.domain_budgets.enrollment_guard import _assert_held, _source_names
    from ai_support.domain_budgets.enrollment_predecessor_schema import verify_migration_catalog

    from .domain_enrollment_policy import _PreparedPolicy
    from .installation_database_io import validate_payload

    _original_owner(owner)
    require(
        type(authority) is _EnrollmentAuthority and authority._owner is owner,
        "domain_enrollment_owner_unavailable",
    )
    authority.recheck()
    domain = owner._lineage.originals.profile.domain
    connection = owner._opened_connection
    require(
        domain in ("knowledge_db", "memory_db")
        and owner._inventory_connection is connection
        and type(owner._inventory_policy) is _PreparedPolicy,
        "domain_enrollment_owner_unavailable",
    )
    owner._inventory_policy.recheck(owner, authority)
    _assert_held(connection)
    require(_source_names(domain) == _NONAPPLICATION_NAMES)
    payload = validate_payload(strict_json(owner._lineage.payload_raw))
    # Repeat the complete catalog/identity/policy check after source locks. An
    # earlier check or an empty tenant-filtered result cannot establish absence.
    verify_migration_catalog(connection, payload["binding"])
    tables, counts, total = _read_nonapplication(connection, owner._local)
    inventory = encode(
        {"domain": domain, "authority_sha256": authority.record.digest, "tables": tables}, MAX_BYTES
    )
    owner._inventory_policy.recheck(owner, authority)
    return EnrollmentInventoryObservation(
        canonical_json(
            {
                "schema_version": 1,
                "domain": domain,
                "authority_sha256": authority.record.digest,
                "source_sha256": digest(inventory),
                "row_counts": counts,
                "source_bytes": total,
                "completion_reserved_bytes": 0,
                "qualified_for_runtime": False,
            }
        )
    )


def _read_nonapplication(connection, check):
    """Fixed SQL mechanics only; the caller owns original custody and catalog admission."""
    tables, counts, total = [], {}, 0
    for table in _NONAPPLICATION_TABLES:
        check()
        rows, content, _metadata = historical._scan(
            connection,
            table,
            remaining_rows=MAX_ROWS - sum(counts.values()),
            remaining_bytes=MAX_BYTES - total,
            check=check,
        )
        tables.append(rows)
        counts[table.name] = len(rows["rows"])
        total += content
    require(not any(counts.values()), "domain_enrollment_unsupported_originals")
    return tables, counts, total
