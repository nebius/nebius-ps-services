# Knowledge and memory research provenance

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

**Runtime decision superseded:** This dated register preserves the evidence and reasoning reviewed at the time. Its Codex/App Server or handwritten-loop selection, host discovery and native-support conclusions are historical. The [current SDK runtime contract](../behavior/sdk-runtime-integration.md) and [pinned SDK source register](openai-agents-sdk-2026-10-28.md) own implementation guidance. Other domain findings remain inputs subject to their stated dates and qualification limits.

Reviewed October 25, 2026 for edition 1.11. This is supporting evidence for the existing [behavior contract](../behavior/knowledge-retrieval-and-memory.md), not a parallel specification or runtime qualification. No external framework code was copied into the design implementation. Architecture decisions are the project’s synthesis; upstream capabilities do not prove integration performance.

## Selected storage and consistency

| Evidence | Finding and design consequence |
| --- | --- |
| [PostgreSQL database organization](https://www.postgresql.org/docs/18/manage-ag-overview.html), [schemas](https://www.postgresql.org/docs/18/ddl-schemas.html) | A connection targets one database; roles exist at cluster level. Use separate databases plus explicit owners, grants, runtime/migration identities and pools. Shared library types do not imply shared records. |
| [PostgreSQL physical recovery](https://www.postgresql.org/docs/18/continuous-archiving.html) | Physical WAL recovery is cluster-scoped. Separate logical databases in one cluster do not have independent physical PITR/failure boundaries. |
| [pgvector retrieval and indexes](https://github.com/pgvector/pgvector#querying) | Exact nearest-neighbor is the baseline; HNSW/IVFFlat trade recall for speed. Filtered ANN requires qualification; iterative scan tuning is not a complete time/work bound. |
| [PostgreSQL recursive queries](https://www.postgresql.org/docs/18/queries-with.html#QUERIES-WITH-RECURSIVE) | Typed SQL relations and bounded traversal can implement the initial graph without a native graph engine. The application must enforce depth, work, cycles, time and output limits. |
| [Service data ownership](https://learn.microsoft.com/en-us/azure/architecture/microservices/design/data-considerations) | Services own data and APIs independently; physical hosting may be shared. We select local outbox/inbox/reconciliation and authenticated immutable evidence references, not cross-database writes. |
| [W3C PROV](https://www.w3.org/TR/prov-dm/) | Provenance distinguishes entities, activities and agents. Complete model-input dependency recording is a project security requirement, beyond model-chosen citations. |

## Open-source patterns inspected

These projects are research references, not selected runtime dependencies. Backend choice, license and hosted-product terms must be assessed separately from a library’s feature list.

| Project/source snapshot | Useful pattern | Adaptation and boundary |
| --- | --- | --- |
| [Hindsight vector adapter](https://github.com/vectorize-io/hindsight/blob/fa359876bcf5ed652c001dac5d40bfcc51d1d41d/hindsight-api-slim/hindsight_api/_vector_index.py), [link expansion](https://github.com/vectorize-io/hindsight/blob/fa359876bcf5ed652c001dac5d40bfcc51d1d41d/hindsight-api-slim/hindsight_api/engine/memories/pg/link_expansion.py), [fusion](https://github.com/vectorize-io/hindsight/blob/fa359876bcf5ed652c001dac5d40bfcc51d1d41d/hindsight-api-slim/hindsight_api/engine/search/fusion.py) | PostgreSQL-based memory, vector retrieval, graph/link expansion and branch fusion. | Implement separate deterministic lexical/dense branches and bounded SQL expansion. Do not inherit a framework’s interpretation of truth, permission or verification. |
| [Graphiti search](https://github.com/getzep/graphiti/blob/5c27edfa8d3e0f49b2571bcebb4261bcc89ee037/graphiti_core/search/search.py) | Temporal evidence graph, hybrid candidate retrieval and neighbor expansion. | Retain exact assertion history and independent valid/recorded time. Backend implementations differ; the inspected Neo4j cosine-scoring path is not evidence that every search uses HNSW. No graph driver or database is adopted. |
| [AutoMem memory API](https://github.com/verygoodplugins/automem/blob/3eaa1f5d4a622db8d85fa9e5f45519fbb67f8876/api/memory.py) | Separate graph/vector projections and memory lifecycle APIs. | Dual-store operations motivate deny-first serving, idempotent projection cleanup and reconciliation. Best-effort deletion across stores is insufficient for this design’s recovery guarantees. |
| [Microsoft GraphRAG query overview](https://microsoft.github.io/graphrag/query/overview/) | Local entity/chunk search differs from global community-report synthesis. | Global generative summaries add ingestion cost, authorization and freshness complexity. Ordinary recall remains deterministic and bounded; corpus synthesis is conditional future work. |

## Interfaces and upstream alignment

[MCP tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools#capabilities), [tool annotations](https://modelcontextprotocol.io/specification/2026-07-28/schema#toolannotations) and [resource audiences](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization#resource-parameter-implementation) support the distinction between tool metadata and execution authority. The project selects separate memory read/submission audiences and credentials, with one Memory backend policy. Protocol publication does not qualify the pinned Codex client/server composition.

The existing upstream Codex Python SDK/App Server integration, native conversation history and compaction remain unchanged. Isolated service runtime configuration disables optional native local memory generation/injection to avoid a competing unmanaged store. This does not alter desktop Codex configuration. Producer outboxes are the durable memory trigger; hooks only supplement them. The existing [agent integration contract](../behavior/agent-execution-and-skills.md) remains authoritative.

## Model candidates

- Main agent: [Token Factory GLM-5.3](https://tokenfactory.nebius.com/?modals=endpoint-details&model-id=zai-org%2FGLM-5.3).
- Memory extraction and optional disabled rewriting: [Token Factory GLM-5.3-Flash](https://tokenfactory.nebius.com/?modals=endpoint-details&model-id=zai-org%2FGLM-5.3-Flash).
- Memory embeddings: [Token Factory Qwen3-Embedding-8B](https://tokenfactory.nebius.com/?modals=endpoint-details&model-id=Qwen%2FQwen3-Embedding-8B), [Qwen model card](https://huggingface.co/Qwen/Qwen3-Embedding-8B).

The Qwen card documents 4,096-dimensional output and flexible dimensions. The 1,024-coordinate prefix plus L2 renormalization is a candidate representation chosen to fit the selected pgvector index profile. It must be compared with full-dimensional exact retrieval. Document/query representation, model revision and prescribed input conventions are pinned together. No latency, recall or price benchmark was performed; the fast extraction model is a candidate, not a measured result. Dedicated endpoint routing keys remain operator-supplied, with no silent public routing or provider fallback.

## License review

| Component | Source-verified license position | Adoption decision |
| --- | --- | --- |
| PostgreSQL | [PostgreSQL License](https://www.postgresql.org/about/licence/), SPDX `PostgreSQL`; permits commercial use without a software license fee, with required notices. | Selected existing storage baseline. |
| pgvector | [Repository license](https://github.com/pgvector/pgvector/blob/master/LICENSE), SPDX `PostgreSQL`; same permissive conditions. | Selected similarity extension; pin and retain notices with the release. |
| Neo4j Community | [2026.10 POM](https://github.com/neo4j/neo4j/blob/2026.10/pom.xml) declares `GPL-3.0-or-later`; [license](https://github.com/neo4j/neo4j/blob/2026.10/LICENSE.txt). GPL is not a noncommercial restriction; distribution obligations still apply. | Not selected. It is inaccurate to call all Neo4j editions paid. |
| Neo4j Enterprise | [Official README](https://github.com/neo4j/neo4j/blob/2026.10/README.asciidoc) states that additional closed-source components require a commercial license. | Excluded from the no-mandatory-license-fee baseline. |
| Memory/graph frameworks inspected | Their own library licenses do not grant backend, hosted-service or model rights. | Research patterns only; no dependency or blanket license approval. |

The Neo4j POM also notes that an executed commercial agreement can supersede GPL terms. No Nebius agreement or distribution-specific legal clearance was inspected. The chosen baseline avoids that dependency entirely.

Every adopted artifact and transitive dependency still requires exact-version license, origin, SBOM and required-notice evidence before release. Independently implement ideas and algorithms; do not erase provenance or rebrand copied expression to evade a license. Software-license fees, infrastructure operation, paid support and model inference costs are different budget categories. This review establishes the selected storage licenses’ published terms, not zero operating cost or legal approval of an unbuilt distribution.
