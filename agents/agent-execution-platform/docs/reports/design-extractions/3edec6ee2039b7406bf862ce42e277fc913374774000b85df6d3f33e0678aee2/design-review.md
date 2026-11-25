# Design review and alternatives

The review preserves the fixed architecture and does not start implementation.

| Category | Decision and evidence boundary |
| --- | --- |
| Product | Case-free Agent Execution and optional support share AEP owners; creation, testing and starting remain distinct. |
| Domain | Commands, Runs, Cases, approvals, workspaces, context and reusable memory retain separate lifecycles. |
| Boundaries | C-16 workers, C-20 controller, dedicated C-21 runtimes and credential-free C-33 execution remain distinct. |
| Data | PostgreSQL domain ownership, full project closure and transitive provenance; derived caches/indexes never own authority. |
| Interfaces | Strict OpenAPI/schema/protocol owners; common 1.41 materialization is separated from wider pending wires. |
| Reliability | Durable outboxes, stable semantic identities, fencing, held unknown effects and independent quiescence. |
| Scale and cost | Finite resource/spend vectors; 10,000 agents and candidate thresholds require measurement. |
| Security | Explicit grants, current rights, immutable approvals, five custody boundaries and no legacy fallback. |
| Operations | Sanitized observability, exact signal profiles, retained builds, coordinated restore and current denial replay. |
| Delivery | Exact 555-scenario first-owner coverage, 129 scoped checks, W-01–W-08 and 8A/8B distinction. |

## Alternatives

| Option | Benefit | Limitation and disposition |
| --- | --- | --- |
| Copy the whole folder unchanged | Preserves original bytes and layout | Carries private bindings, cache/preview tooling and contradictory historical statuses; rejected as the canonical implementation entry. |
| Concise canonical pair plus traced portable references | Preserves detailed obligations and stable IDs with current precedence, source digests and gated roadmap | Selected. Requires link, coverage and privacy checks; original bytes stay private. |
| Rewrite everything into a single new design | Shorter initial navigation | Loses source-level contracts and proof boundaries, and creates unnecessary semantic change; rejected. |

The fixed SDK/Temporal/PostgreSQL/React stack is retained. A simpler deterministic implementation remains appropriate for authorization, admission, scheduling, compilation, effects and verification rules. Models do not own known business transitions.

## AI capability classification

- Deterministic code: identity, authorization, admission, profile closure, schedules, resource/spend accounting, effect execution, receipts and release gates.
- Direct model calls: bounded routing, typed extraction and scoring steps where sequence and stopping are application-owned.
- Deterministic workflows containing model calls: source ingestion, memory publication and known review/evaluation pipelines.
- Bounded agents: exploratory investigation, coding, research and specialist reasoning when observations determine the next action; authority remains application-owned.

Knowledge uses PostgreSQL full-text, pgvector and temporal SQL graph. Graphiti/Neo4j remain deferred; graph capability does not imply another database.
