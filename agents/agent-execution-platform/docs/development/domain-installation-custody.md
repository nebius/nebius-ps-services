# Fresh Knowledge and Memory installation custody

`initialize_original_database(..., domain="knowledge_db")` and
`domain="memory_db"` select source-owned profiles. The default remains
`application_db`. The selector conveys no permission and accepts no custom
runner, database, migration sequence or purpose grant.

## Protected originals and signed inputs

Each domain requires its separately protected custodian files in the supplied
original workspace:

| Domain | Database authority | CA / password | Schema authority |
| --- | --- | --- | --- |
| Knowledge | `knowledge-database-authority.json` | `knowledge-database-ca.pem` / `knowledge-database-password` | `knowledge-schema-authority.json` |
| Memory | `memory-database-authority.json` | `memory-database-ca.pem` / `memory-database-password` | `memory-schema-authority.json` |

New authority/origin formats are
`aep.<knowledge|memory>-installation-<database|schema>-<authority|origin>.v1`.
Their closed canonical objects retain the existing original fields and add the
exact `domain`. Original installation and journal authority digests, deployment,
environment, recovery generation, signed profile and domain binding, target/CA,
pin UID and genesis locator must all agree. Application filenames and closed
formats retain their existing interpretation.

The signed release must select `schema:aep-knowledge-schema` or
`schema:aep-memory-schema` and its exact `wheel:aep-python` dependency.
`capture_migrations` verifies those actual signed originals, captures the wheel
bytes and regenerates the canonical selected manifest. Wheel DTOs and matching
hashes alone are not authority. The non-SQL capture child only describes verified
package contents; SQL runs through the separately authorized fixed child path.

The ordinary package includes `knowledge-migrations.json` and
`memory-migrations.json`. Their fixed manifests/runners are
`aep.knowledge-migrations.v1` / `aep.knowledge-schema.v1` and corresponding Memory
names. Both inventories contain unchanged historical M1/M2, target version 2 and
postconditions version 1. There is no provenance-backfill migration. Application
inventory is 66 with postconditions 16. M66 adds empty mandatory-duty assignment
originals and heads, with fixed catalog verification and no assignment seeding.
M65 adds empty Case-worker bindings after M64 mandatory-duty policy storage and
M63 defaults, preserving all earlier units.
The actual contiguous ledger controls only missing-unit dispatch; completion and
replay verify the fixed current Case, assignment, policy and defaults catalogs without
historical DDL. Full application installation additionally verifies checksum,
provenance and seal originals; the fresh-only initializer still refuses existing
schemas. No migration creates enrollment or other authority originals.

## Two witnessed phases

1. The schema phase requires an absent `aep` schema. It runs actual fixed M1/M2,
   creates immutable checksums and schema-origin metadata, and leaves
   `aep.domain_installation_originals` empty. It does not create application
   platform or journal-pin tables in Knowledge or Memory.
2. The database phase inserts the complete canonical database origin and original
   journal pin/installation locator. A foreign key joins that original to the
   schema's committed database-origin digest. Separate exact readback verifies
   JSON, raw bytes, digests, identity and locator before completion.

Schema witnesses use `knowledge_schema_initializations` or
`memory_schema_initializations`; database witnesses use corresponding
`*_database_initializations` namespaces. Their closed domain-specific records
bind the same original inputs. A conditional prepared-to-dispatched transition
admits at most one create. Cancellation, lost acknowledgments, rollback and
uncertain cleanup never reset that transition. Replay after dispatch observes and
reconciles; absent, changed or ambiguous state stays unresolved.

Catalog verification checks fixed table/function sets, columns, types,
nullability, defaults, enforced constraints and foreign-key triggers, indexes,
function bodies/options, ownership, ACLs, RLS/policies, exact M1/M2 checksums and
canonical immutable origins. Runtime roles receive no metadata access. Owner
UPDATE, DELETE and TRUNCATE of custody metadata are rejected; an existing unknown
schema is never repaired or adopted by this initializer.

## Evidence and limits

The local backend tests exercise real PostgreSQL schema creation, separate
original insertion, direct SQL immutability, catalog tampering and absent-only
refusal. The signed lifecycle tests use the existing original fixture owners for
setup, then actual product capture, witnesses and SQL children. Fault injection
is declared separately; setup or recovery is never counted as a product-owned
transition. Ordinary sdist-to-wheel and fresh installed proofs are separate from
source execution. Original failures remain retained in task evidence.

Operation IDs are checked against reservation/journal operations and every
available protected domain authority pair in the supplied original workspace.
Malformed or ambiguous available siblings fail closed. This interface has no
authoritative inventory of originals in other workspaces, so it cannot establish
global cross-workspace uniqueness. That remains a design/proof gap for the
original custodian; no global uniqueness claim follows from these checks.

This custody establishes installation originals only. It provides no completed
enrollment, allocation-purpose original, spending permission, workload dispatch,
cloud/provider qualification or current runtime authority.

The [selected enrollment owner](domain-enrollment.md) is separate, unimplemented
work. These originals do not satisfy its writer guards, reserved closure capacity
or cross-domain assembly proof. [Service database binding](application-service-database-binding.md)
prepares separate inert identities and does not extend domain-original authority.
