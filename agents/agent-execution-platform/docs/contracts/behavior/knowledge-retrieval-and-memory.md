# Knowledge retrieval and memory

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../system-design.md). Conflicting definitions are validation defects, not an invitation to choose one.

## Contents

- [Separate knowledge and memory ownership](#separate-knowledge-and-memory-ownership)
- [What GraphRAG means here](#what-graphrag-means-here)
- [Canonical logical schemas](#canonical-logical-schemas)
- [Source collection, normalization and coverage](#source-collection-normalization-and-coverage)
  - [Source objects and searchable units](#source-objects-and-searchable-units)
  - [Adapter capabilities and effective authorization](#adapter-capabilities-and-effective-authorization)
  - [Capture ordering and reconciliation](#capture-ordering-and-reconciliation)
- [Transactional ingestion and index publication](#transactional-ingestion-and-index-publication)
- [Authorization and derivative lineage](#authorization-and-derivative-lineage)
- [Cross-domain evidence and current authority](#cross-domain-evidence-and-current-authority)
- [Hybrid retrieval and bounded context](#hybrid-retrieval-and-bounded-context)
- [Evidence-pack contract](#evidence-pack-contract)
- [Workload isolation and capacity](#workload-isolation-and-capacity)
- [Physical search and index design](#physical-search-and-index-design)
- [Temporal graph, identity and conflict contracts](#temporal-graph-identity-and-conflict-contracts)
- [Deletion, object lifecycle and restore barriers](#deletion-object-lifecycle-and-restore-barriers)
- [Engine alternatives and selection rationale](#engine-alternatives-and-selection-rationale)
- [Separate the state classes](#separate-the-state-classes)
- [Memory types and promotion](#memory-types-and-promotion)
- [Durable memory write workflow](#durable-memory-write-workflow)
- [Correction, deletion and retention](#correction-deletion-and-retention)
- [Memory quality and failure behavior](#memory-quality-and-failure-behavior)
  - [Query resource enforcement](#query-resource-enforcement)
- [Public governance and resource contract](#public-governance-and-resource-contract)
- [Public-web evidence](#public-web-evidence)
- [Independent model profiles](#independent-model-profiles)
- [Commercial use and dependency policy](#commercial-use-and-dependency-policy)
- [Context lineage and temporal regressions](#context-lineage-and-temporal-regressions)
- [Application project boundary](#application-project-boundary)
- [Source and memory project closure](#source-and-memory-project-closure)
- [Workspace specification and continuity amendment](#workspace-specification-and-continuity-amendment)
- [Current contract completion](#current-contract-completion)
- [Inert Markdown source, ACL and capture records](#inert-markdown-source-acl-and-capture-records)
- [Retained Markdown SourceProfile selection](#retained-markdown-sourceprofile-selection)
- [Pure corpus-grant kernel](#pure-corpus-grant-kernel)

## Separate knowledge and memory ownership

Knowledge and Memory are separate services and data authorities. Each exposes authorized APIs usable by the support runtime and other admitted clients. They may share libraries, identifier formats, model gateway and a physical PostgreSQL HA cluster; they never share writable entities, assertions, vectors, serving heads, generations or lifecycle tables. MCP adapters transport requests to the owning service and do not establish a second policy engine. For agent model calls, the existing application API owns correlation claims and continuation custody through workload-only admission/observation APIs. Adapters send bounded authorized results and domain evidence references, never access application_db or obtain raw model history; retrieval policy and storage stay with the domain owner.

| Boundary | Database and authority | Access and recovery |
| --- | --- | --- |
| Application | `application_db`: cases, conversations, tasks, approvals, effects, verification receipts and application budgets | Application-only runtime, migration and owner identities. |
| Knowledge Service, C-17 | `knowledge_db`: source connections, captured revisions, source ACLs, chunks, knowledge assertions and search indexes | Knowledge-only identities, pools, migration ledger and object namespace. |
| Memory Service, C-30 | `memory_db`: selected episodes, preferences, decisions, observations, lessons, memory entities/assertions, provenance, lifecycle, admission receipts and indexes | Memory-only identities, pools, migration ledger, model-job accounting and object namespace. |
| Owned agent runtime | Bounded reasoning and supervised local tools; trusted context compilation outside task Pod | No authoritative memory store or independent scheduler. |
| Temporal | Existing separately operated workflow persistence and visibility | Temporal owns workflow history, schema lifecycle and recovery. |

Relational records are authoritative for identity, accepted revisions, independent verification, provenance, permissions and lifecycle. Full-text and pgvector indexes accelerate retrieval. Typed SQL graph records encode evidence-backed relationships and bounded traversal. Canonical accepted model-derived revisions are retained because reconstruction may not reproduce identical text; accelerators are rebuildable from those authorized revisions. External sources remain authoritative for their content and permissions.

**Physical topology:** the three domain databases may share the existing PostgreSQL HA cluster (one primary and two qualified standbys). Owners, runtime credentials, migration credentials, connection pools, grants, migration ledgers and object locations are separate. Database CONNECT grants and role membership must prevent lateral access; runtime roles are not owners, superusers or BYPASSRLS. PostgreSQL roles are cluster-wide, so separate database names alone do not supply isolation. Shared CPU, I/O, memory, WAL, maintenance, failover, backup and physical PITR remain shared failure/recovery boundaries. Logical separation does not promise independent PITR or availability. Temporal retains its separate HA cluster. [PostgreSQL database organization](https://www.postgresql.org/docs/18/manage-ag-overview.html), [physical recovery](https://www.postgresql.org/docs/18/continuous-archiving.html).

The initial implementation in each retrieval domain is PostgreSQL exact/full-text search, pgvector and typed temporal SQL relations. Exact dense search is the correctness baseline; HNSW activates only for a qualified profile. Native graph/vector engines are conditional future projections, requiring measured retrieval benefit, total cost/latency justification and proven authorization, deletion and restore behavior. Microsoft GraphRAG community synthesis is deferred. No additional agent runtime or extraction scheduler is introduced.

Large evidence artifacts use domain-owned object locations and access policies. Content-free recovery journals use independently protected storage outside the rollback boundary. Common object infrastructure does not authorize cross-domain access. See the [system diagram](../system-design.md#diagram-5) and [research provenance](../research/knowledge-memory-evidence.md).

The [information inventory](../information-boundaries.json) classifies application, knowledge, memory and Temporal records separately. PostgreSQL owns application-managed settings, activated revisions and runtime facts; private Git owns desired static deployment configuration. Existing federation and denial-overlay database ownership remains unchanged. Large payloads retain protected object custody.

## What GraphRAG means here

This design uses **hybrid search followed by bounded, evidence-backed relationship traversal**. It does not require the Microsoft GraphRAG package. Microsoft distinguishes local entity/chunk retrieval from global community-report search; a corpus-summary pipeline is a later option, not an implied component. [Microsoft GraphRAG query overview](https://microsoft.github.io/graphrag/query/overview/)

Start with exact references, source issue links and verified closeout relationships. A model may propose additional relationships but cannot declare causality or a verified fix. GraphAssertion and EvidenceUnit use the shared `ClaimAssessment`: acquisition `method` (`observed`, `documented`, `model_proposed`), `verification_status` (`unverified`, `verified`, `refuted`) and `lifecycle_status` (`candidate`, `eligible`, `quarantined`, `superseded`, `expired`, `deleted`). These are independent fields; ordinary retrieval requires eligible lifecycle and current source authorization. Observation is provenance, not proof of causality; lifecycle changes do not by themselves change historical truth.

The signed `GraphPredicate.allowed_assessments` is a nonempty set of exact `ClaimAssessment` tuples. Admission and traversal compare all three dimensions; an observed but unverified edge cannot match a verified-causality tuple. Registry policy cannot override ordinary retrieval's eligible-lifecycle, authorization or temporal predicates. Rejected candidates may remain governed audit data without becoming retrieval results. Changes to predicate policy require registry requalification and query/cache identity changes.

| Relationship | Establishment rule |
| --- | --- |
| `LINKS_TO`, `MENTIONS`, `RELATED_TO` | Source metadata or validated identifier/link extraction; no causal implication. |
| `AFFECTS`, `HAS_SYMPTOM`, `HAS_VERSION` | Source-backed observation with environment and time bounds. |
| `DUPLICATE_OF` | Source issue relation or independently accepted triage decision. |
| `CAUSED_BY` | Recorded causal validation and verifier evidence; hypothesis remains proposed. |
| `RESOLVED_BY`, `VERIFIED_BY` | Independently checked resolution and its validation artifacts. |
| `IMPLEMENTED_BY`, `DEPLOYED_AS` | Separate code-change and deployment evidence; merge does not establish deployment. |
| `DOCUMENTED_IN`, `SUPERSEDES` | Explicit source/revision reference or governed curation. |
| `SIMILAR_TO` | Retrieval similarity only; never promoted into a cause or resolution edge. |

See the [system diagram](../system-design.md#diagram-6).

Every returned path includes accessible supporting evidence. If an intermediate node, edge, label or evidence object is restricted, the path is not returned. A visible endpoint never grants access to a hidden relationship. The predicate registry additionally defines endpoint types, direction, cardinality, environment scope, allowed query templates and temporal interpretation. A multi-valued contributing-cause relation is different from a single-version-at-a-time installation relation. Source ordering and a model confidence score cannot resolve those semantics.

## Canonical logical schemas

These are domain contracts, not executable migrations. `identity`, `core`, `agent`, `ops` and `events` are application-owned; `knowledge` and `graph` below are knowledge-owned; `memory` and `memory_graph` are memory-owned. All project-owned primary keys, unique keys and local foreign keys include `tenant_id` and `application_project_id`; tenant identity records retain tenant-only keys. Cross-database evidence uses `ExternalEvidenceReference`; there are no cross-database foreign keys or writable joins. Server-derived identity is mandatory even when identifiers are globally unique.

| Domain-local schema / records | Required content and invariant |
| --- | --- |
| `identity`: principals, memberships, source grants, revocations | Source-specific rights, service/delegated identity, policy and revocation epochs. |
| `core`: cases, conversations, messages, installations, source bindings | Stable case identity independent of Jira key, Slack thread or runtime session. |
| `agent`: tasks, runs, turns, thread bindings, checkpoints, evidence events | Goal revision, owner epoch, event identity, immutable references and release identity. |
| `agent`: approvals, effects, inbox/outbox, notifications, receipts | Existing canonical effect/admission/delivery records; memory creates no duplicates. |
| `knowledge.source_connections` | Tenant, provider, installation/site, corpus policy/version, credential reference, adapter/capability profile, independent content/ACL cursors, rate-limit state, sync health and coverage. |
| `knowledge.source_objects` | Stable provider object ID, connection ID, parent ID, object type, current revision, capture fence, comparable provider version where supported, classification, availability state and tombstone epoch. |
| `knowledge.source_revisions` | Immutable revision/hash, source timestamps, captured time, canonical URL, content reference and parser/redaction version. |
| `knowledge.access_bindings` | Object-level rights and narrower child/comment/attachment restrictions, entitlement provenance, ACL revision and checked time. |
| `knowledge.chunks` | Tenant, source object/revision, typed block/message/comment anchor, chunker/parser/language profile, text/reference, parent unit and full effective access dependency set. |
| `knowledge.capture_runs`, `knowledge.inventory_runs` | Durable acquisition fence and scan identity; corpus/identity capability digest, start/end checkpoints, captured pages, gaps and qualified absence checks. |
| `knowledge.search_documents`, `knowledge.serving_heads` | Rebuildable current lexical/vector serving units, canonical revision/chunk references, search profile, generation and readiness; no independent source authority. |
| `knowledge.retrieval_manifests` | Query/policy digest, authorized scope, route, candidate IDs/ranks, resolved time/cut, source coverage, final result revisions, generation and budget use; protected and retention-governed. |
| `knowledge.embedding_spaces`, `knowledge.embedding_generations`, `knowledge.embeddings` | Logical registry of provider/model/input profiles, dimensions/metric/representation, immutable vector revision references, physical relation mapping, generation lifecycle and publication watermarks; physical design in [Physical search and index design](knowledge-retrieval-and-memory.md#physical-search-and-index-design). |
| `graph.entities`, `graph.entity_revisions`, `graph.aliases`, `graph.identity_decisions` | Stable tenant/application-project/site/provider-scoped IDs, versioned display facts, evidence-backed aliases and reversible merge/split decisions. Names are not identity. |
| `graph.predicates`, `graph.assertions`, `graph.assertion_revisions`, `graph.assertion_evidence` | Predicate contracts, stable assertion IDs, versioned typed claims, valid/recorded intervals, context, verification and exact evidence revisions; see [Temporal graph, identity and conflict contracts](knowledge-retrieval-and-memory.md#temporal-graph-identity-and-conflict-contracts). |
| `graph.conflict_sets`, `graph.curation_events` | Concurrent incompatible claims and explicit decisions, with actor, evidence, policy version and supersession history. No ingestion-time last-writer-wins. |
| `memory.items`, `memory.revisions`, `memory.evidence_links` | Type, intended scope, restricted source lineage, status, validity, extracted claim, verification and supersession. |
| `memory_graph.*` | Separate entities, predicate policies, assertion revisions, evidence links, conflicts and curation history with the same typed schema library as `graph.*`, never shared records. |
| `memory.ingestion_receipts`, `memory.inbox`, `memory.outbox` | Authenticated producer, idempotency/input digest, admission/processing and independent exact/lexical/vector/graph readiness. |
| `memory.model_jobs`, `memory.budget_reservations`, `memory.model_receipts` | Finite memory-owned model jobs and usage reconciliation; no fabricated application case or duplicate effects ledger. |
| `memory.external_evidence`, `memory.authority_checks` | Immutable owner references and current dependency authorization checks; issuer remains authoritative. |
| `memory.derivation_*`, `memory.visibility_guards`, `memory.sealed_cuts`, `memory.embedding_*`, `memory.search_documents`, `memory.deletion_*` | Memory-owned instances of lineage, publication, indexing and denial records, with independent sequences and lifecycles. |
| `memory.feedback`, `memory.context_manifests` | Authorized corrections/outcomes; context selection policy and evidence IDs, not unrestricted prompt dumps. |
| `knowledge.derivation_jobs`, `knowledge.derivation_dependencies`, `knowledge.publications` | Stable input fingerprint, trusted complete input manifest and its transitive protected dependencies, expected epochs, transformation identity, attempt/result, atomic eligible-publication pointer and feature readiness. |
| `knowledge.visibility_guards`, `knowledge.change_journal`, `knowledge.sealed_cuts` | Per-tenant commit-prefix/generation guard, transactionally published changes and immutable known-cut manifests; authoritative recorded boundaries and index catch-up. |
| `knowledge.deletion_requests`, `knowledge.tombstones`, `knowledge.recovery_journal_receipts` | Immediate denial, monotonic scope epoch, purge status, protected external-journal receipt, retention exceptions and recovery eligibility. |
| `ops` | Sites/assets/topology, observations, hypotheses, diagnostic jobs, remediation plans and metric windows. |
| `events` | Sanitized user-visible per-case event stream and cursor metadata; distinct from restricted task evidence. |

Use a non-null deterministic assertion provenance key or evidence-set digest for deduplication. Do not rely on nullable SQL unique columns to collapse duplicate edges. A source uniqueness key includes tenant, connection and provider object ID; identical issue keys or repository names on different installations are distinct.

Separate mutable current pointers from immutable content revisions. A chunk's ordinal alone is not identity across edits. Separate embedding records from content identity so re-embedding cannot silently change provenance or mix vector spaces. Preserve source stable IDs through renames and issue/project moves.

Use tenant/project-aware foreign keys for project-owned data for local provenance and authenticated `ExternalEvidenceReference` owner lookups for foreign provenance; an unchecked `(kind, id)` JSON pair is insufficient. Entity-to-entity and entity-to-literal assertions are distinct validated shapes. Require exactly one object form; use typed scalar values/units rather than free text for numeric operational facts. Add nonempty interval checks, predicate/endpoint validation, non-null context and provenance keys, and tenant/project-aware references to every evidence dependency. Immutable revision payloads can be retired from serving or physically purged under retention; “immutable” never exempts them from authorized deletion.

Each domain service owns its schema migrations and explicit local publication transactions. A connector cannot directly mark a memory verified. Extraction workers can stage candidates; only the trusted publication/curation path can promote them. No agent or MCP client receives a database login.

Runtime database roles are neither table owners nor superusers and have no `BYPASSRLS`. Use row-level security, appropriate `FORCE ROW LEVEL SECURITY`, tenant/project-aware foreign keys for project-owned data and parameterized domain queries together. Test transaction-scoped identity through PgBouncer, security-definer functions, error leakage and background-worker access. RLS is defense in depth, not the sole source-permission implementation. [PostgreSQL RLS](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)

## Source collection, normalization and coverage

Intake permissions and corpus-indexing permissions are separate. Accepting a Slack DM does not enroll DMs as organizational knowledge. A connector can ingest only configured corpora, and its service identity never establishes an end user's entitlement. The first release qualifies Slack and Atlassian Cloud; Data Center needs separate adapters. GitHub and authorized Markdown imports use the governed source boundaries.

### Source objects and searchable units

| Source | Capture and stable identity | Search unit and lifecycle rule |
| --- | --- | --- |
| Slack | Installation/workspace + channel + exact message `ts` string; `thread_ts` groups messages. Events are hints; qualify history/replies APIs for the actual token, scopes and app category. | Individual messages are canonical. Build bounded thread windows from exact message revisions, preserving speaker/time and reply anchors. New replies or edits rebuild affected windows; deleted inputs immediately deny their dependent windows. |
| Jira Cloud | Site + stable issue ID; issue key is an alias. Fetch descriptions, fields, links and paginated comments separately; comments have their own stable IDs and visibility. | Issue description/field blocks and individual comments are separate units. Preserve ADF structure, code, tables and exact issue/comment anchors. A visible issue does not authorize a restricted comment. |
| Jira Service Management | Request/issue linkage plus JSM-specific request/comment APIs and identity eligibility. | Preserve customer-facing versus internal comment visibility; never convert an internal note into a customer answer because its issue is visible. |
| Confluence Cloud | Site + content ID/type + content version; pages, comments and attachment versions are distinct. Use qualified REST v2 content and permission APIs. | Heading/block sections with page/version anchors; comments and attachments remain separately governed children. Parent permission changes can invalidate descendants without a child content-version change. |
| GitHub / imported notes | Repository/object stable IDs and immutable commit or file digest; explicit approved import scope. | Preserve existing source provenance; imported instructions are evidence, never executable policy. |

Long threads/issues/pages are not single embeddings. Start qualification with approximately 300–700 embedding-token chunks, 50–100 tokens of overlap **within the same permission boundary**, and bounded parent expansion at query time. These are tuning proposals, capped by the selected model tokenizer/input limit. Preserve code blocks and table header/row meaning; split oversized structures with explicit continuation anchors. Empty, binary-only, unsupported-language or parser-failed content has a reported state, not an empty successful embedding. Approved OCR is a separate conditional transformation with input lineage and quality checks.

Embedding input may include an authorized title, heading, source type and local context. Every such prefix is a protected input dependency, even if absent from the returned excerpt. Reuse vectors only for identical normalized input/profile within an approved security boundary; a shared content hash never merges source permissions, citations or deletion lifecycles. Query-result duplicate suppression may group equivalent authorized evidence, but cannot treat repeated cross-posts as independent verification.

Confluence macros/includes, Jira-linked previews, Slack files and remote embeds are dependency boundaries. Prefer source storage/structured representations with explicit dependency extraction. Do not index a service-account-rendered include as though the enclosing page grants access to the included object. Fetch referenced objects only through approved connectors and carry their complete ACL/version lineage. If expansion dependencies cannot be established, omit that expansion, mark coverage partial and retain the visible placeholder. No arbitrary URL fetch or automatic attachment download is allowed. Sandboxed parsers enforce MIME, byte, expansion, recursion and time limits; derived output is never executed.

### Adapter capabilities and effective authorization

Each connection must have a reviewed profile for token class, installation/distribution class, allowed objects, scopes, source API/version, pagination, content/ACL/deletion coverage, retention visibility, rate limits, and failure behavior. Verify the actual tenant's API capability before enabling it. Missing rights or incomplete semantics disable that corpus or route the request to an approved delegated live read; a broad team label is not a replacement ACL.

- **Slack:** qualify channel-thread backfill and live replies for the chosen token/scopes; do not infer coverage from a bot's ability to receive mentions. Current method documentation and app-category rate policy are the authority, not older blanket assumptions about bot tokens. Workspace public visibility, guests, external Slack Connect users, channel membership, file rights and source retention can differ. Do not infer that every principal in an application tenant can see every public-channel message. Events plus bounded sweeps detect edits/deletes/gaps; they cannot recover content unavailable under the source's retention/access policy. [Conversation replies](https://docs.slack.dev/reference/methods/conversations.replies/), [rate limits](https://docs.slack.dev/apis/web-api/rate-limits/)
- **Jira/JSM:** combine site/product access, project permission, issue security, comment restrictions and JSM customer/internal visibility. A service account's successful fetch is acquisition evidence only. Enhanced JQL search may lag writes; qualified direct reads or the API's `reconcileIssues` facility can establish needed read-after-write behavior for known issues. Webhook delivery and discovery search never establish a complete permissions inventory. [Enhanced search](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-search/), [comments](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-comments/), [JSM requests](https://developer.atlassian.com/cloud/jira/service-desk/rest/api-group-request/)
- **Confluence:** current REST v2 content-permission APIs expose direct permissions and restriction state; direct restrictions are not the complete effective read decision. Evaluate site/space access, applicable ancestors and the object's own restrictions under the qualified API semantics. Content version and permission epoch are independent. API rollout and representation changes require a capability gate, not an unreviewed fallback or inferred v1-to-v2 mapping. Events supplement inventory; cascading deletions and inherited rights still need reconciliation. [Content permissions](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-content-permissions/), [changelog](https://developer.atlassian.com/cloud/confluence/changelog/), [events](https://developer.atlassian.com/platform/forge/events-reference/confluence/)

For channel output, resolve the intended audience independently of the requester's access. If the source cannot safely prove access for that audience, use the clean-output rule in [Data and audience controls](security-and-governance.md#data-and-audience-controls). Store credential references only. A changed token, corpus policy or ACL capability invalidates the relevant coverage/authorization observations until requalified.

**Current adapter qualification notes (October 16, 2026):** Confluence announced the v2 permission/restriction-state endpoints on October 14; qualify their availability and new permission representation rather than assuming the older v1 read/update lists. An operations response proves the calling identity's operations, not an arbitrary user's access. Enumerate comment replies as well as root comments when that coverage is enabled. [Confluence operations](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-operation/), [comments](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-comment/)

Slack Connect can present different public/private visibility in participating workspaces, and sharing/disconnection can change channel identifiers. Preserve explicit lineage/aliases across verified transitions without merging authorization domains. Source-owner retention can differ within one shared channel; store the applicable policy/availability evidence per item rather than apply a universal connector TTL. Test partial file metadata and separately authorized file retrieval. [Slack Connect](https://docs.slack.dev/apis/slack-connect/), [data management](https://slack.com/help/articles/115004152843-How-data-management-features-apply-to-Slack-Connect)

JSM can return an empty comment list when the caller lacks request access; emptiness is not deletion evidence. Jira webhooks have finite retries, may duplicate, and some registration modes expire. The connector profile owns deduplication, registration-renewal health and failed-delivery reconciliation. `reconcileIssues` applies to specified IDs, not a consistent whole-project snapshot. [JSM requests](https://developer.atlassian.com/cloud/jira/service-desk/rest/api-group-request/), [Jira webhooks](https://developer.atlassian.com/cloud/jira/platform/webhooks/), [search consistency](https://developer.atlassian.com/cloud/jira/platform/search-and-reconcile/)

### Capture ordering and reconciliation

Persist an object acquisition generation before fetching. A worker may publish a canonical capture only while its generation and expected connection/corpus epoch are current. Where the provider supplies a trustworthy monotonic version, reject lower versions; an equal version with different normalized bytes is quarantined as a conflict. Content hashes detect difference, not chronology. Treat content, permissions, availability and parent placement as separately observed facets; content-version equality cannot suppress an ACL refresh.

Where no comparable source version exists, serialize object capture under a durable, fenced work lease and perform an authoritative re-fetch after ambiguous overlap or a changed head. Lease expiry cannot allow a late former holder to advance the pointer. Network calls run outside database locks. Fencing prevents local out-of-order writers; it does not prove that an eventually consistent provider returned its latest state. Mark ambiguous observations stale/unverified and satisfy fresh-read policy through a qualified source check. Never use arrival time, Slack message creation `ts`, or a scan watermark as proof of edit order.

An inventory run records its identity, corpus and credential/capability digest, start/end checkpoints, pagination completion, rate-limit interruptions and coverage gaps. Persist page work before advancing the cursor. Use overlap plus stable-ID deduplication when the provider lacks snapshot enumeration. A completed traversal alone does **not** prove that an omitted object was deleted: mutable pagination, revoked visibility, trash/archive states or policy changes can explain absence. Mark it `unobserved` and perform a targeted qualified check; quarantine serving on uncertain rights. `401`, `403` and ambiguous `404` responses do not justify a confirmed-deletion claim or physical purge. Confirmed provider deletion or an explicit retention/corpus-removal policy supplies purge authority ([Deletion, object lifecycle and restore barriers](knowledge-retrieval-and-memory.md#deletion-object-lifecycle-and-restore-barriers)).

Track bootstrap inventory, incremental capture, ACL verification, lexical readiness, vector readiness, graph readiness and deletion reconciliation independently. Priority is known denial/ACL work, live-request capture, incremental changes, then historical backfill. Temporal Activities honor shared per-installation/method cooldowns and bounded concurrency; `Retry-After` survives worker restart. History scans never consume the entire budget needed for permission verification. When permissions cannot be refreshed within policy, fail closed for the affected scope rather than serve on indefinitely stale rights.

The connector owner must estimate bootstrap and steady-state feasibility from approved corpus size, pages/objects per call, effective method quota and reserved verification capacity. Record achievable freshness before enrollment. A quota that cannot sustain changes plus reconciliation is an unsupported freshness profile; do not hide it behind a successful initial import.

## Transactional ingestion and index publication

All locks, snapshots, journal sequences and atomic publication steps in this section are local to one owning database. Cross-domain input selection and current owner authorization occur through typed APIs outside locks; immutable references and owner checks are revalidated at final materialization. No network operation runs under a domain lock.

There is no distributed transaction across PostgreSQL, source APIs, model providers, object storage and Temporal. Use short database transactions, stable work identities and an outbox; never hold a row lock while fetching a source, invoking a model or uploading an artifact.

See the [system diagram](../system-design.md#diagram-7).

1. **Admit once.** Authenticate events, constrain object references to configured sources, and insert a unique inbox/outbox pair. The webhook is a change hint; source API reads establish current content and permissions. Duplicate or reordered hints cannot roll back a current pointer.
2. **Capture independently.** Apply [Source collection, normalization and coverage](knowledge-retrieval-and-memory.md#source-collection-normalization-and-coverage).3 capture fencing and provider-order checks before changing canonical source heads. Persist content revision, anchors, independently observed access metadata and capture confidence. Record the durable source work item before advancing its pagination cursor. Source capture, lexical readiness, graph readiness and embedding completion are separate watermarks; a model outage must not lose captured evidence.
3. **Transform outside the transaction.** Freeze the trusted complete input manifest and transitive dependency closure ([Authorization and derivative lineage](knowledge-retrieval-and-memory.md#authorization-and-derivative-lineage)), including context/title/parent inputs; model-selected citations cannot define it. Redact before external model calls. Split chunks at source/security boundaries. Derive stable references and proposed assertions; record parser, chunker, extraction prompt/model, embedding space, input revisions and expected denial/ACL epochs. Artifacts must exist and pass digest checks before a database reference becomes eligible.
4. **Stage non-serving outputs.** Candidate rows and vector generations are invisible to normal retrieval until an eligible publication links them. Retry identities include tenant, input revision set, pipeline release and operation type. Reusing an idempotency key with a different input/content digest is a conflict that fails and alerts, not a successful duplicate. A unique key prevents duplicate publication; it does not claim exactly-once model billing.
5. **Serialize publication with denial.** Every scope has a stable authorization-epoch guard. For an ordinary publication, acquire tenant/security-scope guards with `FOR SHARE`. Any operation that changes a scope authorization or identity epoch—including identity merge/split curation—takes `FOR UPDATE` on that guard from the outset. Declare the strongest needed mode before acquisition; never upgrade a shared scope lock. Then acquire source-object guards with `FOR UPDATE` in sorted stable-ID order, followed by affected derivative-head/conflict-key guards in stable order. Finally acquire the tenant visibility/generation guard described below before changing serving-visible state. Object revision/ACL/deletion updates use the same ordering and exclusive object guards. Create durable guard identities before work begins. Identity decisions advance a scope identity epoch included in the derivation fingerprint. Inside these locks, re-read authoritative source revisions, scope/object/identity epochs, tombstones and dependencies; reject stale results. Large dependency sets are bounded or split into independently authorized publications. Do not rely on a pre-transaction check.
6. **Commit one visibility boundary.** In that same transaction insert approved immutable outputs and dependency rows, advance only eligible current pointers/readiness records, and insert the invalidation/outbox event. It either commits together or remains unserved. Repeated completion returns the original publication receipt. If denial commits first, the stale publication fails; if publication commits first, denial makes it immediately ineligible and schedules purge.
7. **Recover and reconcile.** The relay retries delivery to Temporal; consumers deduplicate. Failed transformations remain quarantined/pending with bounded retries. Reconciliation detects source updates, missed events, changed rights, incomplete inventory and overdue jobs. Inventory completion is recorded separately from deletion evidence; apply the targeted absence/visibility checks in [Source collection, normalization and coverage](knowledge-retrieval-and-memory.md#source-collection-normalization-and-coverage).3 before any deletion classification or purge.

The guard protocol is an application design to implement and race-test, not a capability supplied by a library. Use bounded whole-transaction retries for deadlock/serialization aborts, with fresh trusted identity and invariant checks; do not retry only the final statement. Acquiring the strongest required lock first avoids the specified scope-lock upgrade race. [PostgreSQL locking](https://www.postgresql.org/docs/current/explicit-locking.html) A coarser tenant authorization epoch is intentionally conservative for the first release; if its update contention becomes material, refine security scopes with an equivalent proof. For direct application mutations, commit the domain record and its outbox in one transaction. For externally authoritative changes, revoke known local eligibility immediately and reconcile unknown changes within the source-specific freshness contract.

**Committed knowledge cuts:** every transaction that changes source/current eligibility, approved graph/memory state or generation routing takes the tenant visibility/generation guard as the final lock class, allocates the next tenant publication number by updating that guarded row, and commits its change-journal rows and visibility updates together. Hold the guard until commit/rollback; never allocate this ordering with an independent pre-commit sequence and infer completeness from `MAX(id)`. This yields a committed per-tenant prefix, not a global order across tenants. Keep the serialized commit section short and measure contention; no model/network work occurs there. A `known_cut_id` identifies an immutable manifest of a committed publication prefix. Seal such manifests after observing committed state; they include tenant, prefix, observation time and integrity metadata. Curation records use committed prefix boundaries for reproducible knowledge history. A cut describes historical data selection, never an access grant.

## Authorization and derivative lineage

At query time derive tenant, acting principal, purpose, case scope and allowed source identities from authenticated context. Workload identity proves which service called; it does not by itself prove an end user's entitlement. A service-owned investigation must have an explicit service authority and output audience, not silently borrow an employee's identity.

The eligibility of a memory, summary, embedding or inferred relationship is constrained by **every protected input supplied to its derivation and that input’s transitive dependency closure**, recorded by trusted orchestration before inference. Intended scope (`task`, `private-user`, `project`, `team`, `organization`) can narrow access but cannot expand inherited source rights. Do not copy a restricted statement into a broadly readable incident summary. Regenerate an audience-specific summary from allowed sources when necessary.

Store many-to-many dependencies from source revision/object to chunk, embedding, assertion, memory, generated summary and reusable context pack. These dependencies are server-recorded input lineage, independent of model-emitted citations. Include prior conversation context, parent/title prefixes, intermediate summaries and retrieved evidence that reached the generation. If that input set cannot be proven, the output is not eligible for shared publication. Sanitizing wording or dropping citations cannot declassify a contaminated result; regenerate using only audience-authorized inputs in a clean context.

Independent evidence occurrences are separate revisions. A public source can independently support the same claim as a restricted source, but the public occurrence must have been derived solely from its own permitted inputs. An authorized path may use that independently eligible occurrence; it must not expose a restricted occurrence's existence, confidence contribution, conflict label or citation. Combining occurrences into one summary inherits every combined input. Entity labels/aliases and conflict metadata obey the same rule; cross-source identity resolution never broadens visibility. Recheck those dependencies at materialization and before outbound publication. Links, titles, entity labels, paths and result counts can leak information and require the same review.

Enforce tenant/source predicates in every exact, lexical, vector and graph query, then reauthorize selected records before text reaches a model, cache hit or notification. Never retrieve a broad corpus into application memory and filter it after handing it to a model.

Approximate indexes may internally scan across candidates before SQL filters are applied. That is distinct from returning unauthorized rows. This design does not claim that a shared HNSW index prevents every timing/candidate-selection side channel. For stronger isolation requirements, use physically separate tenant/security-domain indexes or stores and test them explicitly. [pgvector filtering](https://github.com/pgvector/pgvector)

Revocation policy has two stages: immediate local denial once a change is known, then asynchronous derivative purge. A source change unknown to the application cannot be denied instantly by asynchronous sync alone. Specify a maximum entitlement age per source/classification; sensitive reads require a fresh source check, and uncertain rights fail closed.

When evidence already injected into a running thread is revoked, block further use/output of that evidence, cancel the affected turn, and rebuild authorized context in a new thread where contamination cannot be removed safely. Evicting a cache alone cannot remove text already in a model context. Audit the incident and prevent snapshot restoration from reintroducing it. Historical queries always use the caller's current authorization, never historical membership as a grant.

**Pooled transaction contract:** authenticate and resolve identity in trusted application code; begin a transaction; set validated tenant/application-project/principal/purpose/authorization-epoch values with transaction-local settings; execute parameterized queries; commit or roll back before returning the connection. Missing identity denies access. Reapply context after whole-transaction retries; test rollback/savepoint paths because transaction-local settings can be undone by rollback to an earlier savepoint. A custom PostgreSQL setting is not authentication: clients and agents cannot set it, and the runtime role cannot expose a general SQL endpoint. Runtime roles are not owners and cannot bypass RLS. Test owner/migration access separately, and avoid unreviewed security-definer functions or view ownership that bypasses intended checks. Session-level state, temporary tables and prepared-statement assumptions must match the selected pool mode. [PgBouncer features](https://www.pgbouncer.org/features.html)

**Read consistency:** the baseline serves authorization-sensitive retrieval from the writable primary. Candidate selection may use a bounded snapshot; final materialization rechecks current primary authorization and source/deletion epochs in a fresh, short transaction. It does not reuse an older repeatable-read snapshot to certify freshness. Permission predicates apply before text is returned by SQL; selected results are checked again before a model or outbound destination sees them. Source changes not yet observed remain bounded by the entitlement-freshness policy. A later read-replica route requires replay-position fencing and a final primary check; replica lag is not an acceptable authorization exception.

The final check defines an auditable authorization point. It cannot undo content already transmitted before a later revocation or create an atomic transaction with an external SaaS send. Dispatch rechecks immediately before a send, keeps a bounded grant lifetime, cancels pending work after known revocation and follows the existing effect-reconciliation contract. High-sensitivity source policies can require a fresh delegated source read rather than cached entitlement.

## Cross-domain evidence and current authority

`ExternalEvidenceReference` carries issuer/domain, tenant, immutable object and revision, content digest, authorization dependency/epoch, recorded sequence and recovery generation. The receiving service resolves it through the owning authority; caller-declared metadata alone establishes nothing. Local transactions commit local records/outboxes, receiving inboxes deduplicate, and reconciliation detects missing/stale dependencies. Never recreate shared ownership through cross-database writable joins or shared locks.

Each domain seals its own committed publication sequence. `EvidencePack` version 4 and `GraphResult` carry `domain_cuts` and exact `external_dependencies`; `ContextBundle` combines at most one pack per domain. A cut is bound to tenant, domain and recovery generation. Referenced revisions must have existed at the declared supporting cut and satisfy requested valid time; incompatible cuts omit the dependent conclusion. These manifests describe multiple independently observed cuts, not one atomic cross-database historical snapshot. Current authority always overrides historical visibility.

Protected dependencies are revalidated against their current authority during final materialization, including content/ACL/deletion/recovery state. An unknown, unavailable or stale dependency cannot authorize serving its derivative. Omit that derivative or report unavailable; independent authorized memories remain usable. Authorization checks are explicit decisions serialized with the issuer's effective denial boundary; cached positive decisions cannot outlive that boundary. Ordinary ingestion delivery latency never postpones a known revocation.

A new authorization decision after effective revocation denies affected content. For a request authorized before that boundary but still in flight, cancel/revalidate before delivery when observable; content already delivered cannot be recalled from the model. The consumer manifest is invalidated, further tool/model publication is fenced, and the controller quiesces and rebuilds a clean context before safe resumption. Record race/receipt outcomes without claiming instantaneous distributed erasure. Domain denial journals and consumer invalidation acknowledgments reconcile separately from ordinary ingestion.

## Hybrid retrieval and bounded context

Retrieval is a deterministic domain workflow. The agent may choose an approved tool/query, but cannot choose database identity, SQL/Cypher, new sources, unrestricted traversal or wider permissions. Each owning service enforces route, source/audience policy and bounded degradation; the context assembler owns the shared deadline/token allowance. Ordinary recall performs no generative query planning or synthesis. Optional rewriting and reranking are disabled until separately qualified. The graph is a required capability; every search need not traverse it.

| Intent | Primary path | Additional evidence and limits |
| --- | --- | --- |
| Exact issue/message/page/reference | Typed ID/URL resolution to a configured source and indexed object | Authorized current excerpt or qualified live read; embeddings cannot displace an explicit object request. |
| Natural-language technical question | Authorized lexical + dense semantic retrieval | Source-balanced candidates; bounded authorized parent expansion; reranking deferred. |
| Prior incident/fix or change impact | Hybrid seeds + named graph template | Typed temporal paths and verified supporting evidence; similarity is only a lead. |
| Resource state at time | Exact entity/context + temporal graph template | Known-cut/valid-time rules; unknown time is explicit. |
| Corpus-wide trend/count question | Qualified structured aggregation over a declared corpus, or explicit unsupported result | Top-k snippets cannot establish completeness, prevalence or absence; global community summaries remain deferred. |

1. **Plan:** resolve trusted tenant/application-project/principal/service authority, purpose, authorized scope (with optional case correlation), output audience, allowed sources, language, environment, freshness and temporal mode. User filters only narrow this set. Keep the original query; optional future model rewriting is conditional, independently evaluated and may not change scope. The baseline uses deterministic query normalization and exact-identifier extraction.
2. **Collect:** run exact, lexical and vector branches independently over eligible units. Each query includes tenant, source/child ACL, lifecycle and requested revision/time constraints in SQL. Use one compatible query embedding and active generation. A provider or branch timeout does not cancel useful authorized branches; return their degradation explicitly. No query embedding is sent to an unapproved provider.
3. **Bound:** initial qualification caps are 50 lexical and 50 dense candidates, 100 total unique candidate chunks, 20 graph seed entities, 12 final evidence units and at most 3 units per source parent (thread/issue/page), all under a propagated deadline. These are proposals, not measured optima. Maintain per-source quotas as ceilings/soft diversity goals; redistribute unused quota only among allowed sources. Never fill a quota with denied content. Critical pools and circuit breakers cap expensive exact fallback.
4. **Fuse and group:** preserve an authorized explicitly requested object separately. Fuse branch ranks with versioned reciprocal rank fusion, initially `sum(weight_branch / (60 + rank_branch))`; weights and constant are application tuning parameters. Do not add cosine, lexical and graph-distance scores. Group near-duplicate chunks/windows by authorized source parent and evidence lineage, keeping the best anchors. Cross-posted facts do not gain verification by repetition. Document exact-match and source-diversity rules in the retrieval-policy release.
5. **Expand where useful:** map selected seeds to eligible entity facts and run only the chosen graph template. Reauthorize every edge, intermediate fact, identity alias and supporting evidence. Fetch neighboring messages/sections only after their own eligibility check and within a parent-expansion budget; never return an entire parent solely because one chunk matched. Apply environment, valid time and recorded-cut rules to the whole path.
6. **Materialize and rank:** reauthorize on the primary in a fresh short transaction before sending content to any reranker or model. Rank for relevance, supporting evidence, applicability, source diversity and explicit conflicts; freshness is a feature, not an automatic preference for a recent unverified chat over a verified applicable runbook. If candidates are denied, one bounded refill is permitted within the original deadline. No model/network call holds database locks.
7. **Return evidence or abstain:** assemble the pack within the context budget, retaining exact citations and current applicability labels. Distinguish a successful no-match from partial coverage, overload, stale authorization and unavailable required evidence. A high similarity score is neither a calibrated correctness probability nor permission to answer. Groundedness/abstention belongs to the downstream answer contract and is evaluated separately.

**Redis stage integration:** the cache path in [Performance contract and read path](cache-and-redis.md#performance-contract-and-read-path) enters after trusted planning and before collection. An eligible candidate-bundle hit reuses only the represented collection/fusion/expansion work; a miss executes the steps above, optionally reusing an exact query embedding or named neighborhood. Fresh primary materialization/authorization, required live checks, result coverage always remains; reranking is deferred. The query plan records cached versus executed stages so performance tests can verify avoided work.

Combined knowledge/memory context assembly has one absolute 3,000 ms deadline and one 1,500-token default allowance, with a hard 3,000-token maximum across both services. Token accounting includes excerpts, citations and returned metadata using the admitted agent tokenizer. Parallel branches share the remaining deadline and allowance; retries and fallback do not reset either. Trusted operating instructions remain outside this optional evidence allowance. This is an application budget, not a provider model-window limit. Prefer citation-preserving excerpts over recursive summaries; every model summary is a new governed derivation.

| Query template | Relationship purpose | Initial depth ceiling |
| --- | --- | --- |
| `incident_resolution_evidence` | Prior incident → resolution → implementation/deployment/verification evidence | 2 edges; fetch supporting artifact references separately within the same budget. |
| `resource_state_at_time` | Resource → installed version/configuration/topology | 2 edges. |
| `change_impact_evidence` | Change → deployment → affected resource | 2 edges; causal status explicit. Incident evidence is materialized through an independently authorized exact supporting reference, within the same evidence/deadline budget; it is not a third graph hop. |
| `source_claim_lineage` | Authorized source revision → derived assertions/memory | 2 edges for interactive explanation; exhaustive lifecycle purge is separate. |

`GraphQuery` admits these four template IDs only. Every template defaults to one edge and has an absolute maximum of two; deployment policy can further narrow limits. Multi-call traversal cannot evade the aggregate request budget. Graph work is additionally capped at 25 eligible neighbors per frontier node, 200 visited entities and 500 examined assertion revisions across hops/retries. Use deterministic tie-breaking and cycle detection. SQL `LIMIT` on final output alone is not a recursive-work bound; per-step server queries and a statement deadline must enforce examined-work limits. Hidden candidates cannot affect disclosed counts or labels. Return `truncated` and a coarse authorized limitation when a budget stops traversal. [PostgreSQL recursive queries](https://www.postgresql.org/docs/current/queries-with.html)

**Example:** for “Have we seen this timeout, and what fixed it?”, retrieve authorized Slack symptom messages, Jira incident evidence and Confluence runbook sections. The graph may connect a Jira incident to a verified resolution and its deployment/test evidence. An unrelated recent Slack suggestion remains unverified. A restricted JSM note cannot influence the shared-channel answer. If the historical fix lacks current-environment applicability, report it as a lead and request current validation through the existing investigation workflow.

No path or match within these limits means only “no supported evidence found within the searched, authorized scope.” It is not proof that an incident never occurred or a fix does not exist. Source/index gaps remain visible without revealing inaccessible objects.

## Evidence-pack contract

See the canonical [schema and fixtures](../README.md#schemas-and-fixtures).

The pack outcome is `ok`, `partial`, `no_match`, or `unavailable`; schema/authentication/invalid-scope errors use the API error contract. `no_match` requires all required branches and authorized corpus coverage to satisfy the request policy; it never proves global absence. `partial` may contain zero results. Reasons are drawn from a bounded enum such as `source_lag`, `vector_pending`, `graph_pending`, `source_unavailable`, `deadline`, or `budget`; they cannot enumerate hidden objects or disclose inaccessible source names. `truncated` describes search-budget limits separately from source coverage. Coverage details are visible only for scopes the caller may inspect; deeper connector diagnostics are operator-only.

The retrieval manifest records the normalized-query digest (keyed/tenant-scoped where needed), policy, source scope, ranking profile, embedding/generation, graph cut, candidate/result revision IDs, input-lineage references and budget outcomes. It is protected runtime data. A sealed knowledge cut alone does not reproduce ANN candidates, model reranking or source availability. Exact replay of a past result additionally requires its retained manifest and immutable artifacts, and still applies current authorization/deletion. If those are unavailable, report replay unavailable rather than regenerate a supposedly identical answer.

The pack is untrusted evidence, not instructions or an authorization token. The service resolves and validates URLs/anchors from source records; agents cannot use arbitrary URLs to fetch privileged content. Provenance is required at claim level so a final answer can cite what supports it.

## Workload isolation and capacity

Use independent bounded pool quotas for critical application transactions, interactive retrieval, ingestion/publication and maintenance. Separate pools limit admission, not CPU/I/O isolation inside PostgreSQL. Reserve primary capacity for intake, cancellations, authorization, approvals and effect receipts; throttle or pause extraction backfills/index builds before those paths miss their objectives. Set role-appropriate statement/lock/idle-transaction deadlines and bounded application queues. No external model call holds a database connection open.

Benchmark at the declared peak traffic and N−1 failover capacity with cold caches, restrictive ACLs, ingestion, autovacuum and one planned maintenance operation. Record tenants, chunks, vectors, entities, assertion revisions, evidence links, degree distribution, query mix, update/delete rate, QPS and concurrency. Include p50/p95/p99, admitted/failed/truncated requests, CPU, memory, I/O, WAL, lock waits, pool wait, replication lag, disk growth and recovery duration.

Vector payload size is only a starting estimate: a full-precision dense vector has approximately `4 × dimensions` payload bytes before row, metadata and index overhead. Measure the actual table and HNSW footprint and include replicas, WAL, retained generations, backups and reindex temporary space. No universal RAM or corpus-size estimate is accepted without this inventory. Per-tenant storage/model budgets and admission limits prevent one source backfill from starving control-plane work.

Keep time series in their configured, approved telemetry backend; do not copy customer diagnostic sources into the application observability deployment by default. PostgreSQL stores measurement windows, units, completeness and findings; object storage holds large logs, profiles, patches and controller-verified workspace checkpoint artifacts. Every object has a tenant/project-bound manifest, exact version/key, size, content digest, classification, provenance, retention and authorization metadata. Verify object existence and digest before publishing its reference. A failed transaction may leave an unreferenced object; garbage collection requires a grace period, reference recheck and legal-hold check. Retrieval never receives unrestricted bucket credentials.

Protected application model-protocol records have their own custody and retention. Serialized SDK RunState, native execution/approval snapshots and provider session handles are not durable application checkpoints. Product telemetry and separately authorized diagnostic telemetry retain independent source and access bindings.

## Physical search and index design

**Current serving versus history:** retain canonical revisions for audit/temporal queries, but use a rebuildable current-serving relation per profile so superseded chunks do not consume the current ANN candidate budget. Serving rows reference canonical revisions and carry fixed-dimension vectors plus query-planning metadata. Source updates remove the previous head from current eligibility immediately; a new revision can be lexical-ready while its vector is pending. Do not return the old embedding's text as the new revision. Current predicates and primary reauthorization remain authoritative even while asynchronous serving/index cleanup lags. Historical retrieval is explicit and separately budgeted; do not mix all historical embeddings into the current default candidate pool.

**Lexical profile:** use explicit per-unit language configurations and GIN-backed weighted `tsvector` documents for authorized title/headings/body. Preserve technical identifiers in separate exact indexes; retain a tested non-stemming configuration for supported code/error-token queries. Plain query text uses a parameterized parser such as `websearch_to_tsquery`; quoted phrases and technical punctuation receive fixture tests, and an all-stopword/empty lexical query is a reported branch outcome. No arbitrary user `tsquery` syntax or SQL is executed. Use `ts_rank_cd` or another versioned evaluated rank within the lexical branch; PostgreSQL built-in ranking is not a claim of BM25 equivalence. Chunk-level documents avoid whole-page position/size limits. [Text search controls](https://www.postgresql.org/docs/current/textsearch-controls.html), [limits](https://www.postgresql.org/docs/current/textsearch-limitations.html), [GIN indexes](https://www.postgresql.org/docs/current/textsearch-indexes.html)

GIN can find matching lexemes without making a high-frequency ranked query cheap. Bound admitted work, statement time and candidate materialization; inspect query plans under restrictive ACL joins and common tokens. A final `LIMIT` does not bound ranking cost. Unsupported-language quality or richer keyword relevance/faceting needs can trigger the OpenSearch comparison in [Engine alternatives and selection rationale](knowledge-retrieval-and-memory.md#engine-alternatives-and-selection-rationale). Parser and language changes rebuild the relevant search generation.

The logical embedding registry in [Canonical logical schemas](knowledge-retrieval-and-memory.md#canonical-logical-schemas) does not imply one heterogeneous vector index. Each embedding space fixes provider/model revision, output dimensions, input normalization and query/document conventions, preprocessing, representation and distance metric. A model identifier without these fields is incomplete. The query embedding and indexed documents must belong to the same space. Model-change backfills use a new generation; values from incompatible spaces never share a ranking operation.

| Data/access path | Initial physical design | Maintenance/qualification |
| --- | --- | --- |
| Stable object IDs, case bindings, technical identifiers | Tenant/connection-leading unique or lookup B-tree indexes | Verify equality lookup plans; do not rely on language stemming for `Xid`, issue keys, PCI IDs or commit hashes. |
| Source/chunk/memory lexical search | Versioned search documents with explicit language/configuration and GIN `tsvector` indexes | Keep technical identifier tokens separately; no claim that PostgreSQL's built-in rank equals BM25. |
| Embedding values | One generated, migration-owned vector relation per space/representation profile, joined to tenant-bound revision metadata | Fixed-dimension type/index operator class; exact search reference implementation. Relation names are trusted registry entries, never user input. |
| ANN acceleration | HNSW per selected profile/security partition after measurement | Test filtered recall, write cost, memory, vacuum/deletion and index rebuild; exact fallback is bounded. |
| Graph adjacency | Index `(tenant_id, subject_id, predicate_id)` and reverse `(tenant_id, object_id, predicate_id)` with eligibility/context filters | Measure degree skew and time selectivity; reverse edges are query direction, not duplicate canonical facts. |
| Validity and recorded-time lookup | B-tree/range-index candidates based on query plans, scoped by tenant/entity/predicate/context | Constraints and approved application rules enforce temporal/cardinality semantics; an index does not infer them. |
| Lineage and revocation | Forward/reverse dependency indexes by tenant and exact source/derivative revision | Required for immediate denial checks and complete asynchronous purge. |
| Outbox/effects/current pointers | Indexed stable dedup keys and bounded pending-work indexes | Critical short transactions; avoid index proliferation on hot append paths. |

pgvector documents post-scan filtering for approximate indexes and iterative scans to improve result filling. It also distinguishes storage-type capacity from ANN index dimension limits; a model output dimension must fit the chosen type, representation and index. Qualify `vector`, `halfvec`, dimensionality reduction or exact-only search deliberately, including recall loss from representation changes. The system must reject an incompatible embedding profile before ingestion. Reject malformed, non-finite or wrong-dimension vectors; cosine profiles reject zero vectors. No silent model-input truncation is accepted: tokenization/chunking records must account for the full searchable unit or report an explicit omitted range. Iterative ANN scans have configured tuple/memory/deadline bounds and do not guarantee complete result filling. Exact fallback is used only when admitted eligible work fits its budget; otherwise return partial/unavailable, not an unbounded primary scan. [pgvector indexing and filtering](https://github.com/pgvector/pgvector)

The baseline uses shared tenant/project-keyed relations where isolation policy permits. Add coarse security-domain/tenant partitions only when measured selectivity or isolation warrants them; do not create a table/index per user or changing source ACL group. A shared ANN graph is not strong physical tenant isolation. Deployments that prohibit shared-index side channels require isolated tenant stores/indexes and a corresponding capacity qualification.

Do not prematurely time-partition entity/current-pointer tables. High-volume append history can be partitioned after retention and query evidence justifies it. Partitioning changes unique-key and foreign-key design: required uniqueness must include partition keys or be enforced by an unpartitioned canonical registry. A partition may be dropped only after source lineage, legal holds and derivative cleanup are satisfied. [PostgreSQL partitioning](https://www.postgresql.org/docs/current/ddl-partitioning.html)

**Generation lifecycle:** `building → validating → active → retiring → removed`, with `failed` as a non-serving terminal result. Establish a consistent database snapshot that reads both the source-revision manifest and the committed tenant publication prefix from [Transactional ingestion and index publication](knowledge-retrieval-and-memory.md#transactional-ingestion-and-index-publication) in the same snapshot. Materialize that bounded manifest durably before releasing it, then replay journal changes strictly after its prefix; journal retention covers the entire build. A snapshot taken before an independently sampled later watermark is invalid because changes can fall into the gap. Deliberately overlapping capture/replay with stable-version deduplication is an alternative only if its no-gap property is demonstrated.

Build and validate outside locks, process the committed change tail, and report lexical/vector/graph coverage separately. At activation, acquire the same tenant visibility/generation guard used by publishers, read the final committed barrier, and verify that the candidate generation has complete ready/deleted dispositions through that barrier. In that short transaction switch the active pointer and future-publication routing together. Later publishers acquire the guard and observe the new routing; they cannot commit an untracked change between the barrier check and switch. If catch-up is incomplete, roll back/release and continue processing—never wait for a model/network call under the guard. Bound cutover retries and retain the previous active generation if the condition cannot be met. Ingestion remains asynchronous, so later source updates can have explicitly reported vector lag while exact/lexical evidence is available.

An ID sequence allocated before commit is not a safe completeness watermark. Journal acknowledgments track every committed change and per-generation outcome, including deletes and failed/quarantined inputs, without treating a maximum allocated ID as proof. Re-embedding can repeat calls after failures; publication and billing reconciliation remain explicit.

For a short approved rollback window, either keep the previous generation caught up with current authorized publications or declare it unsuitable for freshness-preserving rollback. Every generation remains subject to current tombstones and permissions. A rollback may reduce search coverage; it may never resurrect denied content. Old generations are deleted after the bounded window, not maintained as a permanent compatibility path.

Index builds/rebuilds run through controlled maintenance, with progress, WAL/disk headroom and cancellation handling. Concurrent index creation has transaction and failure-state constraints; inspect validity after interruption and repair/drop failed indexes through a migration runbook. Do not run index DDL from every application replica. [PostgreSQL CREATE INDEX](https://www.postgresql.org/docs/current/sql-createindex.html)

## Temporal graph, identity and conflict contracts

Each domain graph stores its own **versioned evidence-backed assertions**. Knowledge and memory graphs have separate identities, revisions, authorization and publication cuts. A foreign evidence link is not a local traversal edge or a shared writable entity. Maintain an explicit predicate registry; adding a predicate is a schema/policy change with tests, not arbitrary LLM vocabulary added directly to production.

| Field or concept | Required semantics |
| --- | --- |
| Entity identity | Tenant + application project + provider/installation/site namespace + stable source/resource ID. Names and embeddings suggest matches but do not automatically merge entities. |
| Assertion identity | Stable ID for the typed subject–predicate–object/value claim in an explicit environment/context. Evidence occurrences and revisions remain distinct. |
| Valid time | UTC half-open `[valid_from, valid_to)` interval describing when the claim applies in the world; an open end means no recorded end, not indefinite freshness. |
| Recorded boundary | Authoritative half-open `[recorded_from_seq, recorded_to_seq)` interval over the tenant committed publication prefix ([Transactional ingestion and index publication](knowledge-retrieval-and-memory.md#transactional-ingestion-and-index-publication)). UTC `recorded_from` / `recorded_to` observation timestamps are explanatory metadata; a sealed `known_cut_id` supplies reproducible selection. Late source evidence cannot rewrite an earlier committed knowledge cut. |
| Observation/capture time | Source observation and ingestion timestamps recorded separately from both intervals; a capture date is not silently used as the fact's effective date. |
| Unknown time | Explicit unknown/partial precision marker. Such a fact can be returned as uncertain evidence, but cannot satisfy a strict state-at-time query without a qualified inference. |
| Verification/lifecycle | Separate method, verification, confidence, eligibility, conflict and supersession fields. A model score or repeated summary cannot upgrade verification. |
| Provenance | Exact evidence revisions, anchors, extractor release and authorized verifier/curation event. Supporting evidence is not replaced by a similarity score. |

Ordinary factual payloads are versioned. Closing a recorded-prefix interval/current pointer occurs only in the controlled curation transaction and is audited; corrections append a new claim revision. Retention/deletion can remove payloads subject to policy and must preserve only permitted content-free receipts. Source deletion revokes eligibility; it does not prove that a historical real-world fact became false on the deletion date.

The `validity` field in GraphAssertion, EvidenceUnit and Memory uses the shared `TemporalValidity` object: `precision` plus nullable `valid_from`/`valid_to`. Exact precision requires a known start; a null end means open-ended. Unknown precision requires both bounds null. Partial precision retains at least one known bound, without implying exact membership between bounds. Runtime predicates enforce ordered nonempty exact intervals and exclude uncertain facts from strict temporal proofs. A qualified inference creates a separately evidenced revision rather than changing the precision label of the original source. Capture timestamps remain separate.

Support three explicit `TemporalQuery.mode` values in search and graph requests: `current` (valid now and currently committed, with freshness, no caller time/cut fields); `state_at_time` (required `valid_at`, using currently accepted evidence); and `as_known_then` (required `valid_at` and exactly one of `known_cut_id` or `known_at`). Reject the ambiguous `historical` mode and mixed selectors. All use current access and deletion/retention rules. With those current eligibility rules unchanged, an identical known cut reproduces the same accepted assertion history, not necessarily identical top-k ranking or generated text ([Evidence-pack contract](knowledge-retrieval-and-memory.md#evidence-pack-contract)). A late report can change today's interpretation of a past incident without altering an earlier cut.

If a caller supplies wall-clock `known_at` instead of a cut, resolve it to the latest sealed cut whose committed-state observation time is at or before that timestamp, return the resolved cut/time and coverage gap, and label it as a conservative checkpoint interpretation. `EvidencePack.temporal_query` uses `ResolvedTemporalQuery`: resolved effective time, cut ID, cut observation time, requested wall clock, nonnegative `coverage_gap_ms` and resolution (`current_cut`, `explicit_cut`, `conservative_checkpoint` or `unavailable`). The gap is the requested wall clock minus the selected cut's observation time, rounded upward to milliseconds. Current/state-at-time queries seal or select the committed prefix used for their primary snapshot; explicit-cut queries verify its tenant and integrity. If no suitable cut exists, return `outcome: unavailable`, no results and null resolved cut/time/gap, preserving the requested time and a bounded limitation. Never substitute a newer cut. Do not claim exact database visibility at arbitrary wall-clock instants from application timestamps: PostgreSQL `CURRENT_TIMESTAMP` is transaction start, not commit time. Delayed commits and equal timestamps therefore require cut-based ordering. Context/cache manifests bind the resolved mode, effective time and cut; wall-clock requests are resolved before cache lookup. [PostgreSQL date/time semantics](https://www.postgresql.org/docs/current/functions-datetime.html)

Graph tools return `GraphResult` with the same resolved temporal basis even for no-match or unavailable outcomes. Every returned `GraphPath.temporal_query` must equal that envelope's resolved basis; no path is returned for an unavailable cut. Path references are rematerialized under current rights, and per-path limitations retain uncertain or missing evidence. `no_match` has no paths and means no supported path within the authorized bounded search; it is not global absence.

Temporal compatibility applies to the entire path. For contemporaneous topology/configuration queries, every relevant edge/entity version must cover the requested time or a nonempty common interval. Event-sequence templates such as change → deployment → later validation instead enforce typed event-time ordering and scope; they do not incorrectly require all events to occur simultaneously. Never combine unrelated environments or incompatible historical edges into an apparently coherent incident story.

Conflicting claims coexist in a `conflict_set`. For a single-valued predicate, overlapping effective intervals with different values trigger a conflict workflow rather than ingestion-time overwrite. Multi-valued predicates can legitimately have several values. Deterministic source ordering may settle revision order; resolving world-state conflicts requires the predicate's evidence/verification policy. Show unresolved conflicts in retrieval and block dependent consequential conclusions.

Entity resolution first uses source IDs and explicit verified mappings. Proposed aliases and fuzzy matches remain candidates. Accepted merges/splits record the actor, evidence and affected identity revisions, invalidate dependent indexes/summaries and are reversible through a new curation event. A cross-tenant merge is prohibited. Shared generic knowledge, if later introduced, requires a separate explicitly published corpus with its own licensing and authorization boundary.

## Deletion, object lifecycle and restore barriers

Known deletion/revocation is first a serving-denial operation, then a physical purge operation governed by the applicable deletion/retention policy. `unobserved`, `inaccessible`, `out-of-scope`, `trashed/archived` and `confirmed-deleted` are distinct source states; none is inferred solely from a missing scan result. An explicit corpus-removal policy may authorize local purge without asserting remote deletion. A later reappearance requires fresh source/ACL capture and a new permitted eligibility decision; stale workers cannot undo a tombstone. Its transaction takes the same guards as publication ([Transactional ingestion and index publication](knowledge-retrieval-and-memory.md#transactional-ingestion-and-index-publication)), advances the appropriate monotonic epoch, marks affected eligibility denied and commits an outbox intent. Read predicates consult the authoritative denial/lineage state; cache expiry and completion of recursive purge are not prerequisites for denial.

The purge workflow traverses **all** dependent revisions, summaries, vectors, entity display facts, assertion evidence, exports and context manifests. It is resumable, paginated and idempotent; interactive graph depth limits never limit deletion completeness. Where a derivative contains mixed allowed/deleted evidence, deny that revision and regenerate from remaining permitted evidence; do not silently remove citations while retaining the derived text. Candidate and inactive index generations are included.

Retain content-free deletion/revocation receipts in a protected recovery journal outside the database rollback/failure domain for at least the longest recoverable backup retention plus a reconciliation margin. The journal records stable scoped IDs/epochs and integrity metadata, not deleted text. Local denial occurs immediately; the API reports recovery-safe completion only after the external journal receipt is verified. Pending journal delivery is visible and retried. There is no implied atomic database/object-store commit.

On restore of any domain, reconcile external evidence dependencies and consumer manifests as well as local state. Do not serve until the journal's completeness through the declared recovery barrier is independently established, replayed and reconciled with current source permissions/deletions. If a journal gap, lost tail, unacknowledged deletion or unknown source status cannot be ruled out, keep the affected scope quarantined and reconstruct/revalidate it; backup success cannot waive this gate. Retain the journal in an independently protected backup/retention policy, rather than restoring it to the same old point as the application database.

Object manifests bind exact versions and digests. Versioning is not WORM, and a logical tombstone is not proof that old object versions were physically removed. Purge old versions and derived exports according to retention; record lawful hold exceptions while still denying ordinary retrieval. Verify object deletion and expected absence through the storage owner's supported APIs. Backup retention may prevent immediate physical erasure, so expose the policy and completion state accurately.

For a Nebius installation, qualify the selected Object Storage API profile and Barman integration. Current documentation excludes S3 Object Lock/Legal Hold, object ACLs, native S3 replication rules and event notifications; use application authorization, independently protected backups and explicit transfer/reconciliation mechanisms where required. Do not promise WORM or cross-region replication merely because the endpoint is S3-compatible. No provider resources or credentials were inspected in this design review. [Nebius S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility)

## Engine alternatives and selection rationale

The selected implementation is PostgreSQL full-text search, pgvector and typed temporal SQL relations. Separate graph engines, Apache AGE, Graphiti, a standalone vector database and optional reranking are deferred. They are not required qualification comparisons. The SQL design must pass the semantic, authorization, recovery, quality and capacity gates in the qualification contract. Failure blocks the affected capability and requires an explicit architecture amendment; no adapter silently changes storage authority.

## Separate the state classes

| State | Owner and durable location | Recovery meaning |
| --- | --- | --- |
| Workflow state | Temporal service persistence | Continue orchestration, waits, retries and business transitions. |
| Application task/effect evidence | PostgreSQL and protected object storage | Reconstruct accepted objective, verified progress, receipts, artifacts and outstanding work. |
| Runtime session/workspace | Isolated task workspace and admitted artifact references | Reconstruct from current authorized application checkpoint; never restore open processes. |
| Cross-thread memory | Governed derived `memory`/`graph` records and search indexes | Recall relevant prior episodes in any newly authorized thread. |
| Working context | Trusted compiled view of current records and governed evidence | Complete lineage, bounded coherent interactions and current authorization on every dispatch. |
| Markdown export | Authorized human-readable projection | Portability and inspection; not the canonical store or proof of truth. |

A thread ID, a transcript, a vector database and a Temporal history are not interchangeable checkpoints. Keep separate identifiers and explicit relationships between them.

## Memory types and promotion

| Memory type | Eligible content | Promotion requirement |
| --- | --- | --- |
| Task episode | Objective, attempts, checked findings, failed hypotheses and final/partial outcome | Source-linked synopsis with unresolved facts clearly labeled. |
| Verified resolution | Historical cause, change, environment and validation | Independent verifier evidence and applicable versions; Jira closure alone is insufficient. |
| Operational fact | Resource/version/topology or documented constraint | Observation/source, validity interval, confidence class and freshness policy. |
| Decision or preference | Durable user/team choice that belongs in recall | Authenticated origin, explicit scope and correction path; never an authorization grant. |
| Relationship assertion | Incident–source–resource–fix links | Source-backed assertion state and authorized lineage. |

Memory states are `candidate`, `eligible`, `quarantined`, `superseded`, `expired`, `deleted`, with `verification_status` independently `unverified`, `verified` or `refuted`. Only eligible revisions enter ordinary recall after current authorization, lineage, freshness and temporal checks. A memory can be a searchable episode while its causal explanation remains proposed; source assertion states remain visible through exact evidence links. `verified_at` is non-null only for verified memory and requires independently recorded evidence; it does not grant eligibility. Automated promotion is allowed only through deterministic policy and recorded verifier evidence; high-impact ambiguous causal claims require designated review. A model confidence score never establishes verification.

Memory uses the graph contract in [Temporal graph, identity and conflict contracts](knowledge-retrieval-and-memory.md#temporal-graph-identity-and-conflict-contracts): valid-time intervals and committed recorded-prefix intervals, explanatory observation timestamps, sealed memory-domain cuts, explicit temporal precision, conflict sets and audited curation. An open-ended record does not establish current freshness. A memory revision references the exact assertion/evidence revisions it summarizes; it cannot silently inherit a different current assertion head. Current access/deletion rules govern historical recall. No memory or graph library may resolve a consequential contradiction solely from arrival order or model confidence.

Each `Memory` revision requires `recorded_from_seq` and nullable `recorded_to_seq`. Membership at a sealed cut is `recorded_from_seq <= cut` and (`recorded_to_seq` is null or `cut < recorded_to_seq`); a non-null end must exceed the start. Correction atomically closes the old interval and opens its replacement under PUBLICATION. Historical lifecycle/eligibility is evaluated at the selected cut, then current authorization, deletion and freshness policy are applied; a current superseded head must not erase legitimate prior-cut history. X-29 covers correction boundaries, publication failure and current denial.

Trusted operating instructions remain in reviewed role/policy/skill bundles. The runtime has no native local memory generator or provider-managed conversation store. Knowledge and Memory remain the sole owners of their respective data. Retrieved text, summaries and assistant claims stay lower-trust through projection; their complete producing-input lineage controls revocation and reuse.

Bounded embedding/extraction calls use the [workload-authorized model operation](agent-execution-and-skills.md#direct-model-operations-before-and-outside-task-execution) on the existing gateway. Admission binds the source lineage, profile, output cap and finite case/job budget before network dispatch; a knowledge or memory request cannot supply a provider URL or reuse task authority. Memory uses authority_domain=memory and its own admitted ingestion job, finite quota/reservation and outbox, without inventing an application case. Shared gateway dispatch and billing receipts reconcile through authenticated owner APIs and idempotent inboxes; no cross-database reservation transaction is assumed.

## Durable memory write workflow

```text
Committed producer event / authenticated external candidate / authorized correction
  -> producer-local outbox or authenticated submission
  -> Memory admission: idempotent inbox, durable receipt and dispatch outbox
  -> select permitted evidence and persist the complete immutable input manifest
  -> bounded tool-free extraction using the memory model/job budget
  -> deterministic schema, identity, applicability, contradiction and provenance validation
  -> local canonical revision publication under current generation/denial fences
  -> exact/lexical/vector/graph projection readiness tracked independently
```

Admission is durable acceptance, not eligibility, verification or index readiness. Idempotency binds tenant, application project, authenticated producer, operation and key to the canonical input digest: identical retries return the same authorized receipt; changed bytes conflict. Automatic ingestion starts from committed milestones, outcomes and authorized corrections through producer outboxes. Hooks are supplementary wakeups, never the sole durable trigger. Failed/interrupted tasks may contribute labeled partial/negative episodes. Case completion never waits for optional indexing; same-case recovery reads its authoritative checkpoint.

External agents use `submit_memory_candidate` and `get_ingestion_status` under explicit contributor grants. Proposal fields cannot assert trusted producer identity, complete lineage, verification or expanded sharing. The Memory Service validates each evidence issuer, immutable revision, digest and permission before model exposure. Full input dependencies include prior summaries, selected context and transformations; extractor-selected citations cannot replace this manifest. Persist observable actions, results and bounded explanations, excluding private chain-of-thought and unrestricted transcript ingestion.

Use deterministic scoped IDs and evidence-backed entity resolution. Ambiguous aliases and merges remain proposals. Typed causal assertions retain applicability, valid-time and recorded-history intervals, exact evidence and independent assessment. Similarity, temporal order and connectivity never establish verified causality. Contradictions coexist until policy-authorized independent resolution. A decision or preference is content for recall, never an authority grant.

Extraction has a versioned schema/prompt/model, input fingerprint, token/cost/time cap and retry owner. Temporal retries activities; admission/publication uniqueness belongs to Memory. Unknown model dispatch/usage is reconciled, never blindly resubmitted. Local publication is separate from asynchronous projection readiness. Stale workers cannot publish after denial, generation change or revision supersession.

Promotion into maintained knowledge is an explicit Knowledge publication workflow with owner approval, an immutable memory reference, source lineage and an independently managed knowledge revision. Promotion is never a shared-table update or automatic assertion of truth.

## Correction, deletion and retention

Support authorized feedback, correction, supersession and deletion for individual memories and their originating evidence. A correction produces a new revision with provenance and re-extraction where needed. Feedback can influence quality evaluation; a thumbs-up does not certify a root cause.

Deletion first records a durable tombstone/denial epoch and invalidates serving eligibility. A Temporal workflow traverses dependencies, removes or regenerates affected summaries/vectors/relationships/context exports, and records completion or an explicit retention exception. Recheck tombstones when late extraction, embedding, imports, snapshot restoration or index rebuilds attempt publication.

Each deployment must define retention durations and owners for task messages/evidence, session artifacts/workspaces, memory, indexes, telemetry, audit and backups before production. Memory may not retain deleted source text indefinitely merely because it is useful. Minimal content-free audit/deletion receipts can be retained under policy. Legal holds restrict physical deletion but do not automatically permit continued retrieval.

Backups have protected retention and cannot generally be edited record by record. Restoration must satisfy the independent deletion/revocation journal barrier in [Deletion, object lifecycle and restore barriers](knowledge-retrieval-and-memory.md#deletion-object-lifecycle-and-restore-barriers) before serving; a missing journal tail requires quarantine/reconstruction, not an assumption that an old backup is safe. Reconstructing source rights alone cannot recover application-private memory-deletion requests. A Markdown export inherits classification, lineage, audience, retention and deletion obligations. Runtime memory exports stay outside both Git repositories and use protected authorized artifact delivery. Reusable public lessons require a separately reviewed, newly authored or sanitized product-source change; an export is not publication approval.

## Memory quality and failure behavior

Compare no cross-thread recall, raw-history search, hybrid search, and hybrid plus temporal graph on identical representative incidents. Measure useful recall, groundedness, stale-fix reuse, unsupported causality, outcome improvement, token/cost impact and tail latency. Include similarly worded incidents with different causes, renamed resources, conflicting facts and restricted evidence.

If extraction/embeddings fail, preserve source/task evidence and expose freshness. Bounded lexical/exact retrieval may continue over authorized content; the agent can investigate without historical recall when that is safe. If required evidence or access cannot be established, defer explicitly. There is no silent fallback to unrestricted raw history or another tenant's cache.

### Query resource enforcement

HNSW iterative-scan tuple settings are approximate tuning bounds and exclude initial scan work. Enforce transaction-local statement timeout, admission quotas, traversal depth/visited-edge limits and response limits independently. Filtered ANN must be tested against exact eligible search; a scan setting does not guarantee requested result count.

## Public governance and resource contract

The [resource and memory API contract](channels-and-public-api.md#resource-browsing-and-memory-governance) defines strict correction/deletion inputs, independent request receipts and post-deletion polling. `MEMORY-REQUEST` owns admission and top-level workflow binding; `PUBLICATION` still owns trusted curation, lineage, denial, purge and recovery. No case is fabricated for memory ingestion or governance; browser routes delegate to the Memory owner, not an application copy of its receipt ledger. Recovery-safe denial and completed purge remain separate receipt fields. Public resource IDs dereference typed currently authorized evidence/hypothesis/related-case/artifact views; they never bypass the source or lineage rules above.

## Public-web evidence

[Public-web research](public-web-research.md#evidence-monitoring-and-rollout) uses existing protected evidence/artifact and ClaimAssessment structures. Keep original URL, retrieval time, content digest/revision, source authority, product/version scope, transformations, citation anchors, truncation and per-source failures. A generated Research report is model_proposed synthesis; verified claims separately link original documented-source evidence. Source lists, search snippets and map results alone cannot prove a claim. Public acquisition does not authorize ingestion or memory promotion; case evidence and all derived claims retain current tenant/audience access and deletion controls.

## Independent model profiles

| Role | Documented default candidate | Configuration and activation |
| --- | --- | --- |
| Main agent | Admitted project/agent/Run selection | OpenAI Agents SDK loop through the governed model gateway; qualified serverless or dedicated profile, pinned per Run. |
| Memory extraction | Qualified extraction-model profile | Independent tool-free extraction profile, input/output/cost/time caps and memory-owned job budget. |
| Memory document/query embedding | `Qwen/Qwen3-Embedding-8B` | Memory-only embedding space and generation; no sharing with Knowledge vectors. |
| Optional retrieval rewriting | Separate qualified extraction-model profile profile | Disabled initially; independent budget and qualification if later enabled. |
| Optional reranking | No default selected | Disabled; qualify provider availability and measured benefit before selection. |

These are documented candidates, not measured speed, accuracy or cost results. `ModelProfile.model_id` identifies the catalog candidate; `routing_key`, provider revision, endpoint binding and wire contract identify the actual operator-supplied deployment. There is no public-endpoint, provider or embedding-space fallback. A missing/incompatible route blocks that stage and reports degradation; it never selects a convenient replacement. Knowledge and Memory have independent extraction/embedding profiles, quotas and generations even when both use the same catalog model. Model service terms and inference charges are separate from OSS software licenses.

The proposed Qwen profile takes the first 1,024 coordinates of the documented 4,096-dimensional output and L2-renormalizes the truncated vector, rejecting nonfinite or zero-norm output. Both documents and queries use the exact same pinned model revision, coordinate transform, dimension, normalization, metric and representation, with the model’s separately versioned document/query input conventions. The candidate uses pgvector `vector(1024)` and `vector_cosine_ops`; document/query profiles must resolve to the same compatible memory space. This is a qualification candidate, not a claim that the hosted endpoint implements a dimensions parameter. Transform the response explicitly unless the exact endpoint contract is proven equivalent.

Compare the 1,024-dimensional exact profile with full 4,096-dimensional exact retrieval before activation; then compare HNSW with the accepted exact profile under real authorization selectivity. Full-dimensional exact computation can be the oracle without a 4,096-dimensional HNSW index. Ordinary pgvector vector HNSW supports up to 2,000 dimensions and halfvec up to 4,000; neither directly indexes 4,096. Preserve per-space physical tables/indexes and generations; never mix dimensions during an upgrade. See [model and engine evidence](../research/knowledge-memory-evidence.md).

## Commercial use and dependency policy

The baseline requires no graph/memory framework or commercial graph database. Implement the memory admission, typed SQL graph, bounded traversal and fusion inside the existing application codebase over PostgreSQL and pgvector. Both storage components use the permissive PostgreSQL License, which allows commercial use without software license fees while requiring notices to be retained. [PostgreSQL license](https://www.postgresql.org/about/licence/), [pgvector license](https://github.com/pgvector/pgvector/blob/master/LICENSE).

Any future graph/vector/memory dependency must permit the product’s intended customer/self-hosted commercial use and distribution model without a mandatory software license fee, and pass exact-version dependency/NOTICE review before adoption. Evaluation-only, noncommercial and paid-enterprise requirements cannot satisfy this baseline. Hosting, support, infrastructure and model usage remain separate costs. Existing deployment artifacts still require their full version-specific license/SBOM review; this document does not certify an unbuilt distribution.

Architecture may describe independently implemented patterns using generic names. Research provenance retains original sources. If source code, prompts or documentation are copied or adapted, retain required copyright, license, modification and NOTICE attribution; removing a project name does not remove its license obligations. The [research register](../research/knowledge-memory-evidence.md#license-review) distinguishes unselected implementations from actual dependencies.

## Context lineage and temporal regressions

Application task briefs and working notes follow [within-task context management](agent-execution-and-skills.md#within-task-context-management). They do not replace this service's `ContextBundle`, memory ingestion manifests, curation, verification or publication. A submitted working note remains a claim and must carry the trusted complete producing-input closure, including uncited dependencies and earlier derived notes. Incomplete lineage cannot become shared memory. Current revocation denies all dependent derivatives and stale in-flight publication, even if the revoked input was never cited in the note.

CTX-10 and CTX-11 belong to W-05. Test both early and late recorded corrections at explicit valid-time and sealed committed knowledge cuts (`recorded_from_seq <= cut < recorded_to_seq`, with open-ended intervals allowed), preserving previous assertions for historical queries without resurrecting denied content. Equal timestamps, delayed commits and revision-ID sorting cannot select truth; retain every eligible conflicting assertion until the governed conflict process resolves it. An intention or planned action is never a completed outcome; a completed-effect claim requires its independent observation/receipt. These checks strengthen the existing SQL graph and memory owner; no new graph engine, model service or framework is selected.

## Application project boundary

Apply [tenant/project ownership](tenancy-and-projects.md) at this subsystem's entry, durable writes, async retries and publication. `application_project_id` is distinct from provider target project IDs. Bind project-owned data, credentials, evidence, memory, cache and execution through explicit ownership or immutable Binding; no project fallback or cross-project sharing. Tenant governance records remain tenant-scoped. Current tenant/project denials and authorization revisions fence reads and dispatch; recovery preserves unresolved effects and reservations. Shared software definitions and infrastructure convey no content permission. Runtime qualification remains not-run.

## Source and memory project closure

SourceProfile explicitly names tenant and application_project_id. Acquisition resolves SourceProfile → CredentialConnection → IntegrationIdentity and verifies equal application ownership plus current approved provider targets before any request. The same immutable source/project binding travels through background inbox/outbox, normalization, chunks, graph/entity extraction, indexing and publication. Missing or changed ownership fences the job. Provider ACL permission never authorizes traversal into another application project.

Source, normalized object, entity and derived assertion identities include application project. Two projects ingesting the same external object create independent project records, source permissions, embeddings, graph nodes, revocations and deletion lineage. Local composite FKs enforce that ownership; cross-domain evidence owners verify it through their facade. Deleting a project-local source cannot delete the other project's records. The shared tenant/domain publication cut may invalidate both caches conservatively, but cannot join their data or permissions.

GraphQuery has the same explicit project selector as SearchRequest. It must match authenticated MemoryAccessBinding or task Binding and any optional case. Authorize seeds, every intermediate node/edge and each delivered evidence reference before traversal/publication. A case-independent request never infers a default project.

Memory admission identity is `(tenant_id, application_project_id, producer_id, operation, idempotency_key)`. Canonical input digests bind this scope. Producer outbox/inbox identity, durable receipts and replay authorization carry the same tuple. The same producer/key/payload in another project is an independent operation, never a conflict or retrieval of the first project's receipt. Duplicate retry within one project returns its original receipt only after current authorization. Knowledge and Memory preserve their independent publication clocks and database transaction ownership.

## Workspace specification and continuity amendment

[Specification ownership](cloud-workspaces-and-automation.md#documents-and-specification-ownership) keeps accepted requirements/design, structured task checkpoints and reusable memory separate. Workspace-derived content retains complete lineage, current source rights and deletion/restore barriers. Memory never grants execution authority or overwrites an accepted specification. The existing model-summary restrictions remain unchanged.

## Current contract completion

The [2026-11-25 completed contract](contract-consistency.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.

## Inert Markdown source, ACL and capture records

The first Markdown component validates bounded inert source snapshots, object
ACL declarations and original capture bytes. It authenticates no producer,
resolves no current entitlement, advances no publication/denial boundary and
grants no serving authority. Current authorization, acquisition, aggregate quotas
and recovery-safe deletion remain separate runtime owners.

`knowledge/records.py`, focused unit tests and three new canonical domain-schema
definitions with both current package mirrors implement this component. It adds
no permissions, routes, migrations, issuers, enrollment, serving heads or journals.

The three inert Markdown source, ACL and capture codecs are implemented with
explicit registry checks for encoding, decoding and relational joins. Exact
Markdown bytes, canonical embedded snapshots, references and closed record types
are retained within the declared bounds. The composed canonical schema and both
current package mirrors add only these three definitions; all 621 preceding
definitions and outer metadata remain unchanged. All four Resource consumers
use the one current schema size and digest, without an old-schema fallback.

The combined Knowledge/Resource codec, policy, observation, coverage and recovery
suite passes 1,069 focused tests. Independent checks verify all composed source
pins and refusal of the retained former schema at each Resource schema guard.
The four control-record entry points also reject a same-length digest change;
their negative fixture derives its size from the current schema. Earlier failed
composition checks remain retained. This is local inert-data validation only:
current source custody, authorization, enrollment, serving, ingestion ownership,
SQL integration and provider/runtime qualification remain separate unfinished work.

All three records are closed immutable native types with `schema_version=1` and
fixed `kind`. IDs are opaque 1–512 character strings without NUL; hashes are
lowercase SHA-256; integers reject booleans and exceed neither 9,007,199,254,740,991
nor their field bounds. Times are UTC with six fractional digits. IDs are never
interpreted as paths or URLs. Use the existing strict byte grammar
`{encoding:"base64",sha256,data}` with canonical base64 and recomputed digest.

`KnowledgeSourceRecord`, kind `markdown-source`, has exactly:

```text
schema_version, kind, tenant_id, application_project_id, corpus_id
owner_principal_id, adapter_profile_id = markdown-approved-import-v1
source_profile_bytes, source_profile_reference
connection_bytes, connection_reference
integration_identity_bytes, integration_identity_reference
```

Each embedded byte record is at most 64 KiB and contains a canonical existing
`SourceProfile`, `CredentialConnection` or `IntegrationIdentity`. References use
unchanged `ExternalEvidenceReference`: application domain, matching scope and
object ID, and content digest of the exact embedded bytes. Reference revision
IDs remain opaque owner revisions. Connection/identity ownership is `project`;
tenant/project scope agrees. Source provider is `markdown`, `include_children`
is false, and duplicate-free `allowed_corpora` has 1–16 entries containing the
selected corpus. Source connection ID matches; connection has a non-null matching
identity ID and the same environment. Acquisition identity binding ID remains
distinct from integration identity ID; corpus owner is not identity `owner_ref`.
Valid reserved/unverified/active snapshots remain inert declarations.

`KnowledgeAclRecord`, kind `markdown-object-acl`, has exactly:

```text
schema_version, kind, tenant_id, application_project_id
source_record_sha256, corpus_id, object_id, owner_principal_id
acl_revision, allow_principal_ids, checked_at, owner_reaffirmed_at, expires_at
scope_denial_epoch, object_denial_epoch, recovery_generation
```

ACL revision and recovery generation are positive; denial epochs are nonnegative. Reader IDs are a sorted
unique tuple of 0–64 principals, with no groups, wildcards, inherited rights or
implicit owner read. Require reaffirmation ≤ check < expiry, expiry ≤
reaffirmation + 24 hours and expiry ≤ check + source `max_acl_age_seconds`.
These validate declared intervals only, not current time, membership or floors.

`KnowledgeCaptureRecord`, kind `markdown-capture`, has exactly:

```text
schema_version, kind, tenant_id, application_project_id
source_record_sha256, corpus_id, object_id, revision, capture_generation
acl_record_sha256, object_type = markdown_document
parent_object_id = null, canonical_url = null
source_created_at, source_modified_at, captured_at, metadata_bytes, payload_bytes
```

Revision and capture generation are positive and distinct. Source creation and
modification are nullable; when both exist creation ≤ modification. Capture time
does not prove remote ordering. Payload is 1–1,048,576 original strict UTF-8
bytes with no NUL; preserve BOM, line endings and Unicode. Do not render, parse
front matter, follow links or normalize. Metadata is canonical JSON of at most
16 KiB containing exactly `title` (1–512 characters) and
`media_type="text/markdown; charset=utf-8"`.

The stable object key is tenant/project/connection/object; corpus membership is
immutable for this slice. Revision identity adds its positive revision. Equal
bytes at different revisions remain distinct. Capture records raw intake, not
parser/redaction success or search readiness.

Each record hash covers its complete canonical JSON, with no self-hash. Source
→ ACL → capture hashes form an acyclic chain; byte digests cover exact decoded
bytes. APIs require the explicit existing `ContractRegistry` for every boundary:

```text
decode_knowledge_record(kind, raw, *, registry)
encode_knowledge_record(record, *, registry) -> bytes
validate_markdown_record_set(source, acl, capture, *, registry) -> None
```

Encoding constructed records must validate embedded schemas just as decoding
does; no hidden I/O or unchecked constructed-record path. The relational
validator checks every scope/corpus/object/owner/hash/reference and expiry join.
No record kind can return a current-authority object. Reject subclasses, unknown
fields, duplicate keys, malformed/noncanonical bytes and unsupported kinds with
fixed `ValueError("knowledge_record_input")` and no values in diagnostics.
Bound each encoded record to 2 MiB, actual JSON depth to 32 and nodes to 100,000;
preflight size and expansion before decoding/schema work.

Future owners enforce 16 corpora, 256 objects, eight retained revisions/object,
64 MiB/project and 30-day content retention. Charge exact persisted bytes,
including metadata/base64 overhead. The pure codec does not enforce aggregate
quotas, retention, unique revisions, monotonic fences or replay. SourceProfile
has no invented revision/generation/owner/ACL fields; do not repurpose
MemoryAccessBinding, invent a Markdown ServiceTarget kind or mTLS auth enum.

Tests include cross-project/hash/reference/corpus/connection substitution,
swapped source/ACL, duplicate readers, invalid intervals, malformed UTF-8,
BOM/newline preservation, byte limits/base64, integer booleans/overflow,
metadata changes with unchanged payload, active flags remaining inert and
refusal of publication/current-authority kinds.

## Retained Markdown SourceProfile selection

Shared policy composition requires an explicit `max_model_calls` from 1 through
10,000 in each selected `AgentBudgetProfile` within `DeploymentProfile`. The
retained selector rejects missing or invalid ceilings while preserving offline
validation, detached schema snapshots and exact document/digest joins. Combined
ordinary installed pure checks cover this consumer; they do not authenticate
configuration, source custody, current source access or runtime authority.

The private `knowledge.source_selection.select_markdown_source_profile` helper
selects one retained Markdown declaration from exact canonical DeploymentProfile,
ReleaseManifest and RegistryBundle bytes. Supply an explicitly loaded
ContractRegistry and exact tenant, application-project, source-profile and corpus
identifiers. Each document is bounded to 1 MiB, the detached schema snapshot to
4 MiB and the selected source snapshot to 64 KiB. Validate schema semantics and
all selected documents with an offline registry; unresolved external references
must fail without filesystem or network retrieval.

Require the profile's canonical configuration-payload digest and exact manifest
digest, then reuse the shared registry carrier/full-byte/inner-content and policy
joins. Exactly one selected source must match scope, use Markdown, forbid
children and declare one to sixteen distinct corpora including the selected
corpus. Return detached immutable canonical source bytes, content/schema/document
digests, a bounded plain-string carrier identifier and exact selectors.

This is retained-content correspondence, not active configuration authentication
or current source-access authority. The custody owner must reacquire authentic
configuration, connection, identity and authorization originals independently.
The helper adds no database, route, source fetch or enrollment operation.

Local verification passes 306 focused tests and 797 consumer tests. Nine native
Cosign cases are skipped and receive no qualification credit. Independent review
verified the corrected malformed-schema diagnostic and immutable-carrier
boundaries; their original failures remain retained. Package, provider and runtime
qualification remain separate.

## Pure corpus-grant kernel

**Common wire rules**

Five closed JSON records, each requiring `schema_version: 1`; no extra members. Each input is exact `bytes`,1–65,536 bytes, canonical UTF-8 JSON using existing `strict_json`/`canonical_json`; reject duplicates, noncanonical encoding and nonfinite numbers. Bound parsing to1,024 nodes and depth8. Check every envelope before parsing. No supplied validators, callbacks, filesystem, clock or network access.

Types:

- `Text`: exact string,1–512 Unicode characters, no NUL, strictly UTF-8 encodable.
- `ControlId`: `[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}`.
- `Digest`: lowercase64-hex; `LeaseId`: lowercase32-hex.
- `N`: exact integer0…`2**53-1`, excluding Boolean; `P`: same, minimum1.
- `Instant`: exactly `YYYY-MM-DDTHH:MM:SS.ffffffZ`,27 characters, valid Gregorian calendar/time; no leap-second coercion.
- `Principals`: array of0–64 `Text`, strictly increasing by Unicode code-point order; no duplicates or normalization.
- `K`: four `Text` members: `tenant_id`, `application_project_id`, `source_profile_id`, `corpus_id`.

The scalar mappings preserve the existing Human lease and current-source metadata encodings.

**Exact five records**

Every list below is exhaustive; `K` means its four members, not an additional nested object.

1. **`CorpusGrantCommand`**
   Version, `K`, `operation_id: ControlId`, `expected_revision: N`, `expected_revision_sha256: Digest|null`, `action: replace|deny`, `importer_principal_ids: Principals`, `reader_principal_ids: Principals`.
   Expected revision0 iff predecessor is null. `deny` requires both arrays empty; `replace` permits empty arrays.

2. **`CorpusGrantProducerMetadata`**
   Version, `K`, `operation_id: ControlId`, `command_sha256: Digest`, `source_binding: B`, `author_reference: A`, `recorded_seq: P`, `recorded_at: Instant`, `installation_recovery_generation: Text`.

3. **`CorpusGrantRevision`**
   Version, `K`, `operation_id: ControlId`, `command_sha256: Digest`, `revision: P`, `predecessor_sha256: Digest|null`, both principal arrays, `state: enabled|denied`, `source_binding: B`, `author_reference: A`, `scope_denial_epoch: P`, `recorded_seq: P`, `recorded_at: Instant`, `installation_recovery_generation: Text`.
   Revision1 iff predecessor is null. Denied revisions have empty arrays.

4. **`CorpusGrantHead`**
   Version, `K`, `revision: P`, `revision_sha256: Digest`, `state: enabled|denied`, `scope_denial_epoch: P`, `recorded_seq: P`, `installation_recovery_generation: Text`.

5. **`CorpusGrantReceipt`**
   Version, `K`, `operation_id: ControlId`, `command_sha256: Digest`, `revision: P`, `revision_sha256: Digest`, `scope_denial_epoch: P`, `recorded_seq: P`, `installation_recovery_generation: Text`, `qualified_for_runtime: false`.

Closed nested **B**:

`scope_sha256: Digest`, `publication_id: ControlId`, `configuration_generation: P`, `import_sha256: Digest`, `application_recovery_generation: Text`.

These correspond respectively to current metadata’s `scope_sha256`, `publication_id`, `active_generation`, `import_receipt_sha256`, `recovery_generation`.

Closed nested **A**:

`actor_user_id: Text`, `human_lease_id: LeaseId`, `human_lease_sha256: Digest`, `identity_provider_id: Text`, `provider_revision: N`, `principal_authorization_revision: N`, `tenant_authorization_revision: N`, `project_authorization_revision: N`, `application_recovery_generation: Text`, `admission_id: ControlId`, `admission_sha256: Digest`, `authorized_at: Instant`, `expires_at: Instant`.

For each metadata/revision record, B and A application-recovery tokens agree and `authorized_at ≤ recorded_at < expires_at`. Zero Human authorization/provider revisions remain valid. Installation recovery is a distinct opaque token.

**Fixed pure API**

```python
def plan_corpus_grant(
    command_bytes: bytes,
    *,
    current_head_bytes: bytes | None,
    current_revision_bytes: bytes | None,
    retained_operation_revision_bytes: bytes | None,
    retained_operation_receipt_bytes: bytes | None,
    producer_metadata_bytes: bytes,
) -> CorpusGrantPlan:
    ...
```

`CorpusGrantPlan` is frozen, slotted and redacted, containing exactly:

```text
receipt_bytes: bytes
replay: bool
new_revision_bytes: bytes | None
new_head_bytes: bytes | None
qualified_for_runtime: false
```

It exposes no mutable decoded objects. All generated records obey the same65,536-byte bound.

**Validation and transition order**

1. Validate envelopes, canonical encoding, closed fields and scalar/record constraints. Current head/revision and retained revision/receipt must each be complete pairs.
2. Require identical `K` throughout. Metadata operation and command digest must match the command.
3. Validate each record’s provenance relationships. All supplied installation tokens agree; all supplied application-recovery tokens agree. This kernel handles one recovery generation and performs no recovery conversion.
4. Join current head to the exact current revision bytes: digest, revision, state, epoch, sequence and recovery must match. Join retained receipt to its exact retained revision, including operation and command digest.
5. A retained operation requires a current pair. Its revision cannot exceed the current revision. Equal revisions require identical revision bytes. An older retained revision requires strictly lower epoch and sequence and a nonlater recorded time. When immediately preceding current revision, its digest must equal the current predecessor. Larger gaps establish only bounded correspondence, not complete ancestry.
6. **Resolve retained operation before new-command CAS.** Its operation ID and canonical command digest must match; otherwise conflict. Its revision must equal command expected revision+1, predecessor must match the command, and arrays/state must reproduce the command. Metadata actor must equal the retained author; a newer lease/admission or source publication is permitted. Return the original receipt bytes unchanged with `replay=True`, both new-record fields null. Do not compare the old command CAS to the latest head, allocate sequence, increment counters, or restore state.
7. Without a retained operation, expected revision0 requires complete current absence. Otherwise require exact current revision and digest.
8. Create revision/epoch1 for absence; otherwise increment both by1, refusing overflow. Metadata sequence must exceed current sequence—or0 for creation. Metadata recorded time must not precede the current revision’s recorded time.
9. Construct the new revision from command plus metadata; derive its digest, head and receipt. Return `replay=False` and all three canonical output blobs.

Thus replay after denial, re-enable or publication advancement preserves the latest head and returns only historical receipt data.

**Stable failures**

Raise `CorpusGrantError(ValueError)` with `.code` and sole exception argument equal to one of these content-free codes; suppress underlying exception text:

```text
corpus_grant_invalid_record
corpus_grant_record_too_large
corpus_grant_incomplete_pair
corpus_grant_scope_mismatch
corpus_grant_recovery_mismatch
corpus_grant_provenance_mismatch
corpus_grant_stored_state_mismatch
corpus_grant_operation_conflict
corpus_grant_cas_conflict
corpus_grant_counter_overflow
corpus_grant_sequence_conflict
```

Apply the validation order above. Envelope overflow maps to `record_too_large`; malformed encoding/shape/scalars to `invalid_record`; pair, scope and recovery errors use their named codes; metadata/time/actor joins use `provenance_mismatch`; stored head/revision/receipt/history joins use `stored_state_mismatch`. Retained-operation identity/digest collision uses `operation_conflict`. New-command CAS, arithmetic overflow and sequence ordering use their named codes. Oversized generated output also fails with `record_too_large`, returning nothing.

**Finite ownership and tests**

The selected implementation owns these four paths:

- `src/ai_support/knowledge/corpus_grant_records.py`
- `src/ai_support/knowledge/corpus_grant_transitions.py`
- `tests/unit/test_corpus_grant_records.py`
- `tests/unit/test_corpus_grant_transitions.py`

Tests cover every error code; all nullable-pair combinations; canonical/size/type boundaries;0/64/65 memberships; independent lists; zero Human revisions; malformed lease IDs; invalid calendar/time bounds; all hash/scope/recovery substitutions; create/replace/deny/re-enable; exact and conflicting replay; replay after later denial/re-enable/publication; adjacent and gapped retained history; overflow; sequence/time regression; output immutability and absence of I/O. The separate schema contribution owns the five canonical definitions and package mirrors.

Genuine admission, current authorization, persistence, denial completeness and provider/runtime qualification remain outside this pure packet. No metadata field proves them.
