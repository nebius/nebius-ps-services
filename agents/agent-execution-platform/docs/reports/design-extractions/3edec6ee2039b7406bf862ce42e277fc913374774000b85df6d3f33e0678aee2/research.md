# Research and applicability

Checked 2026-11-25. Local intent came from the frozen Edition 1.41 package. Current primary retrieval checked decisive integration constraints; no infrastructure, provider call, browser journey or application runtime was executed. Existing dated research remains provenance and was not re-run in full. Unsupported current claims remain explicitly gated.

| Evidence | Version/scope | Supported claim and limitation |
| --- | --- | --- |
| [EV-SDK](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/models/interface.py) | v0.24.0 | Public Model response and stream seams support the selected application adapter; exact serialization and provider behavior still require qualification. |
| [EV-SDK-SANDBOX](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/sandbox/session/base_sandbox_session.py) | v0.24.0 | The sandbox base class exposes the selected execution seam; application admission, custody, deadlines and containment remain separate responsibilities. |
| [EV-SDK-APPROVAL](https://github.com/openai/openai-agents-python/blob/v0.24.0/docs/human_in_the_loop.md) | v0.24.0 | Serialized SDK state does not authenticate its submitter or grant application authorization. |
| [EV-TEMPORAL](https://docs.temporal.io/activity-definition) | current documentation | Activity completion can be lost before acknowledgment; external effects require stable identity and reconciliation across repeated execution. |
| [EV-TEMPORAL-CAN](https://docs.temporal.io/develop/python/workflows/continue-as-new) | current Python documentation | Continue-As-New starts a fresh execution history; application identity, command cursors, authority and budgets must survive separately. |
| [EV-K8S](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/) | current documentation | Requests govern scheduling; CPU limits throttle and memory enforcement is reactive. Resource profiles need measured margins and observation. |
| [EV-GVISOR](https://gvisor.dev/docs/user_guide/compatibility/) | current documentation | gVisor does not implement every Linux interface; the exact workload/runtime composition requires tests. |
| [EV-POSTGRES](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) | PostgreSQL 18 | Owners and privileged roles can bypass row security; non-owner application identities, scoped keys and real isolation tests are required. |
| [EV-POSTGRES-RESTORE](https://www.postgresql.org/docs/18/continuous-archiving.html) | PostgreSQL 18 | Physical WAL recovery restores the cluster; logical database separation does not establish independent physical recovery domains. |
| [EV-REDIS](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/) | current documentation | Asynchronous replication can lose acknowledged writes; the selected cache-only authority and bounded bypass remain necessary. |
| [EV-GRAPHITI](https://github.com/getzep/graphiti) | current upstream | Temporal graph and provenance capabilities inform comparison only. The accepted baseline uses PostgreSQL and defers a separate graph engine. |
| [EV-CACHE](https://developers.openai.com/api/docs/guides/prompt-caching) | current model-specific documentation | Caching behavior and usage depend on the model profile; TTL is neither a deletion deadline nor a latency guarantee. |
| [EV-REACT](https://react.dev/learn/build-a-react-app-from-scratch) | current React guidance | A Vite-style client SPA needs explicit routing, data-fetching and styling choices, consistent with the selected client architecture. |
| [EV-QUERY](https://tanstack.com/query/latest/docs/framework/react/guides/important-defaults) | current TanStack Query | Automatic refetch, retries and retained inactive cache require explicit scope/logout and authority-aware policy. |
| [EV-WCAG](https://www.w3.org/TR/WCAG22/) | WCAG 2.2 | AA requires all applicable A and AA criteria, including focus, target-size and accessible-authentication obligations. |
| [EV-OAUTH](https://www.rfc-editor.org/rfc/rfc9700.html) | RFC 9700 | PKCE and exact redirect binding address authorization-code injection; connection and issuer binding remain security boundaries. |
| [EV-MCP](https://modelcontextprotocol.io/specification/2026-07-28/changelog) | 2026-07-28 | Selected MCP revision uses per-request protocol/capability metadata and removes the older initialization handshake; no downgrade is implied. |
| [EV-SKILLS](https://agentskills.io/specification) | current specification | Skill frontmatter and progressive disclosure describe loading metadata, not application permission or effect authority. |
| [EV-BUILDKIT](https://github.com/moby/buildkit/blob/master/docs/rootless.md) | upstream rootless guidance retrieved 2026-11-25 | Rootless examples include relaxed sandbox/security settings. They do not prove the selected restricted gVisor composition. |
| [EV-OCI](https://github.com/opencontainers/distribution-spec/blob/v1.1.1/spec.md) | OCI Distribution v1.1.1 | Digests identify content; tags are mutable references. Generic distribution support does not establish a provider no-overwrite guarantee. |
| [EV-HELM](https://helm.sh/docs/topics/registries) | current Helm documentation | OCI chart push and digest-based installation are supported workflows; exact registry and media-type behavior still requires qualification. |
| [EV-NEB-VERSION](https://docs.nebius.com/kubernetes/versions) | retrieved 2026-11-25 | 1.36 is recommended; freeze exact chart/operator/runtime compatibility separately from provider support. |
| [EV-NEB-NODES](https://docs.nebius.com/terraform-provider/reference/resources/mk8s_v1_node_group) | current node-group schema | Template labels and taints affect newly created nodes and do not trigger rollout; protected-name keys are ignored. |
| [EV-NEB-SFS](https://docs.nebius.com/kubernetes/storage/filesystem-over-csi) | current CSI guidance | Filesystems must be available on every node eligible for a CSI driver; task volume restrictions alone do not establish host isolation. |
| [EV-NEB-WIF](https://docs.nebius.com/cli/reference/iam/federated-credentials/create) | current federation schema | Inbound federation binds issuer and external subject to an IAM principal; eligibility, audience rejection and resource permits remain independent checks. |
| [EV-NEB-OIDC](https://docs.nebius.com/kubernetes/networking/oidc-public-endpoint) | current MK8s guidance | Managed Kubernetes exposes an issuer; discovery does not establish target trust, actual grants or revocation behavior. |
| [EV-NEB-OUTBOUND](https://docs.nebius.com/iam/wif/index) | current outbound WIF | Outbound exchange requires an existing IAM access token and does not solve inbound Kubernetes bootstrap. |
| [EV-NEB-S3](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility) | current regular/filesystem bucket matrix | Regular buckets document conditional operations; filesystem conditions are best effort. Object Lock and Legal Hold are unsupported. |
| [EV-NEB-REGISTRY](https://docs.nebius.com/container-registry/authentication) | current registry guidance | Docker and Helm authentication are documented; anonymous public distribution and immutability require exact destination evidence. |
| [EV-NEB-METRICS](https://docs.nebius.com/observability/metrics/ingest/prometheus-instance) | current ingest profile | Metrics remote write uses Bearer authentication; it is distinct from log and trace write profiles. |
| [EV-NEB-LOGS](https://docs.nebius.com/observability/logs/ingest/opentelemetry-collector) | current ingest profile | Logging uses a distinct OTLP/gRPC configuration, raw static-key Authorization and project metadata. |
| [EV-NEB-TRACES](https://docs.nebius.com/observability/traces/direct-ingest) | current ingest profile | Tracing uses OTLP/gRPC TLS with Bearer and iam-container; generic HTTP trace suffixes are not interchangeable. |
| [EV-NEB-READ](https://docs.nebius.com/observability/metrics/ingest/index) | current custom-metric guidance | The documented custom-metric guidance does not establish the minimum read-only privilege needed by the selected profile. |
| [EV-TOKEN-FACTORY](https://docs.tokenfactory.nebius.com/api-reference/inference/create-a-response) | current API reference | POST /v1/responses, tools and streaming are documented; exact model semantics, retention, cancellation and accounting remain qualification obligations. |

## Research routing and specialist use

`research` assessed each domain and retained section/contract/acceptance mappings. `nebius` provided design-only constraints, using Nebius documentation tools first and Tavily for the separate Token Factory corpus, a linked pinned logging example and an unresolved gVisor query. OpenAI documentation and pinned official SDK sources supported the fixed runtime. Tavily retrieved other official project specifications. No internal organizational lookup was needed; private deployment bindings are outside the reusable product contract.

`app-stack`, `ai-agent-design` and `ai-stack` selection were skipped because the supplied architecture, agent behavior and component choices are already fixed; no replacement was selected. `system-design-rules` reviewed all ten categories; see design-review.md. `maintain-project-specs` owns canonical pair publication. `align` owns the final document/traceability check. No skill-source learning edits were in scope.

## Evidence interpretation

Supported review items mean accepted and source-supported design obligations. They do not mean that each schema property was independently executed or that every historical citation was refreshed. Per-section semantic review, structural schema/API coverage and original acceptance obligations are distinguished. Exact dependency closure, provider profiles, capacity, quality and production qualification remain later evidence.
