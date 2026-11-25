# Final design evidence — 2026-11-08

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

This register supports edition 1.32. It covers the platform, support subsystem,
execution, identity, data, infrastructure, operations and delivery boundaries.
Local contracts were inspected first. Current Nebius/OpenAI/Microsoft documentation
connectors were used where available; official project documentation/source was
retrieved through Tavily for the remaining vendors and pinned SDK source. No
private environment, credentials, cloud inventory or customer data was queried.
Earlier research registers remain dated provenance, not current release locks.

## Primary evidence and design implications

| ID | Retrieved primary evidence | Supported fact and AEP decision |
| --- | --- | --- |
| E01 | [Agents SDK v0.24.0 package](https://github.com/openai/openai-agents-python/blob/v0.24.0/pyproject.toml), [public Model interface](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/models/interface.py) | The selected SDK has a public model seam and bounded dependency ranges, including OpenAI Python 3.x and Pydantic 2.x. Retain the selected SDK; lock the complete tested dependency graph. An upstream range is not a release qualification or a promise that another provider implements Responses. |
| E02 | [OpenAI sandbox architecture](https://developers.openai.com/api/docs/guides/agents/sandboxes) | Trusted orchestration and code execution have separate responsibilities. AEP retains its own C-20/C-21/C-33 control and effect boundaries; vendor examples do not certify AEP isolation. |
| E03 | [Temporal retry policies](https://docs.temporal.io/encyclopedia/retry-policies), [Python failure handling](https://docs.temporal.io/develop/python/failure-detection) | Activity retry can replay work; timeouts do not reconcile remote effects. Keep finite application retry/deadline budgets, stable operation identities and explicit unknown outcomes. Hook attempts require independently proven quiescence before retry. |
| E04 | [Continue-As-New](https://docs.temporal.io/develop/python/workflows/continue-as-new), [Python message passing](https://docs.temporal.io/develop/python/message-passing) | New executions have fresh history under the Workflow ID; handlers must finish or have deliberate ownership before workflow completion. Persist application cursors/receipts and use stable Run identity across rollover. |
| E05 | [Kubernetes resource management](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/) | Requests affect scheduling; CPU throttling and reactive memory/OOM enforcement differ. Finite limits alone do not prevent a node outage. Keep memory reservation equality, measured response margins and independent containment. |
| E06 | [Node Allocatable](https://kubernetes.io/docs/tasks/administer-cluster/reserve-compute-resources/) | System/kubelet reservations reduce allocatable capacity. Count effective Pod resources and additional margins once; prove managed settings and N−1/rollout placement. |
| E07 | [gVisor architecture](https://gvisor.dev/docs/architecture_guide/intro/) | A userspace kernel reduces host-kernel exposure but is not universal application compatibility or resource qualification. Keep the hostile-code gate and a fixed supported runtime profile. |
| E08 | [PostgreSQL 18 row security](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) | Owners/privileged roles and integrity checks have special behavior. Use non-owner runtime identities, forced RLS where applicable, composite ownership keys, current authorization and non-disclosing errors; prove pooled connection resets with real transactions. |
| E09 | [pgvector](https://github.com/pgvector/pgvector) | Approximate searches can filter after index scanning; iterative scans remain bounded by settings. Qualify recall and work for selective tenant/ACL cohorts against exact eligible search. Shared indexes require noisy-neighbor measurements, not only absence of unauthorized returned rows. |
| E10 | [CloudNativePG 1.28 failover](https://cloudnative-pg.io/docs/1.28/failover) | Failover quorum strengthens synchronous promotion safety; asynchronous commits and manual promotion cannot retain the same durability claim. Pin a supported tested release and verify transaction settings, quorum and primary fencing. |
| E11 | [PostgreSQL continuous archiving](https://www.postgresql.org/docs/18/continuous-archiving.html) | WAL recovery is a physical cluster recovery procedure with archive prerequisites. Separate logical databases on one cluster do not create independent physical PITR or failure domains. Restore drills must include domain barriers and external effects. |
| E12 | [Redis Sentinel](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/) | Sentinel failover depends on agreement, reachability and client behavior. Keep Redis non-authoritative and bound cache-bypass load; test partitions and recovery rather than infer HA from replica counts. |
| E13 | [MCP 2026-07-28 authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization) | Audience-bound tokens and protected-resource authorization do not permit token passthrough or application privilege elevation. Each enabled transport/server revision still needs conformance, credential renewal and cancellation tests. |
| E14 | [Agent Skills specification](https://agentskills.io/specification) | Skills can package executable resources. Treat uploaded instructions, scripts and hook outputs as untrusted inputs; descriptors and signatures do not grant authority. |
| E15 | [GitHub MCP GitHub App authentication](https://github.com/github/github-mcp-server/blob/main/docs/github-app-auth.md), [Rovo supported tools](https://developer.atlassian.com/cloud/rovo-mcp/guides/supported-tools/) | Authentication and exposed tool capability are transport/provider-specific. Qualify exact supported server modes and scopes; preserve AEP's single domain owner for writes and do not expose vendor write tools as a bypass. |
| E16 | [Token Factory Responses](https://docs.tokenfactory.nebius.com/api-reference/inference/create-a-response), [Tavily MCP](https://docs.tavily.com/documentation/mcp) | Public API/tool availability does not prove provider wire equivalence, safe retries, token accounting or data policy. Use exact model/provider/adapter conformance and independently scoped public-web credentials. Tavily extraction was partly noisy; retain the existing provider-specific register and qualify its actual endpoint before enablement. |
| E17 | [Microsoft OIDC](https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc), [existing SSO analysis](corporate-sso-2026-11-07.md) | Identity-provider protocol configuration and AEP authorization remain separate. Preserve the selected confidential authorization-code/PKCE contract, exact callback/issuer/client bindings, local recovery and application revocation; do not copy optional implicit-flow examples into it. |
| E18 | [Nebius federated credentials](https://docs.nebius.com/cli/reference/iam/federated-credentials/index), [MK8s issuer endpoint](https://docs.nebius.com/kubernetes/networking/oidc-public-endpoint) | Federation is documented with public-preview and custom-external-issuer eligibility conditions. Inbound exchange into Nebius is distinct from Nebius-issued tokens used with external providers. Activation requires exact issuer/audience/subject and tenant eligibility proof. |
| E19 | [Nebius S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility) | Object Lock/Legal Hold, native bucket replication rules and S3 notifications are unsupported in this documented profile. Versioning is not WORM. Select explicit copy/verification and separated deletion authority; verify recovery-journal protection against the declared threat/failure model. |
| E20 | [Nebius registry management](https://docs.nebius.com/container-registry/registries/manage), [OCI Helm registries](https://helm.sh/docs/topics/registries/), [Cosign verification](https://docs.sigstore.dev/cosign/verifying/verify/) | Digest-bound installation and signer verification are explicit controls. Retrieved Nebius documentation did not establish the required anonymous first-party distribution property. Keep anonymous pull/push-denial tests mandatory; do not invent a public-registry guarantee or silently change the distribution contract. |
| E21 | [OpenTelemetry resiliency](https://opentelemetry.io/docs/collector/resiliency/), [sensitive data](https://opentelemetry.io/docs/security/handling-sensitive-data/) | Persistent queues can still lose data on disk exhaustion, failure or retry expiry. Collect less, use allowlists/redaction and bounded queues; telemetry is not the authoritative audit/effect ledger or the fast resource safety loop. |
| E22 | [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html), [SSE standard](https://html.spec.whatwg.org/multipage/server-sent-events.html), [Slack Events API](https://docs.slack.dev/apis/events-api/) | Problem details, event reconnection and Slack's acknowledgment/retry behavior are transport semantics. Durable admission, current authorization, ordered catch-up and business idempotency remain application responsibilities. |
| E23 | [OWASP SSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html) | URL syntax alone does not stop destination changes or DNS rebinding. Revalidate resolved destinations and redirects at the actual mediated connection boundary for probes, web research and extensions. |
| E24 | [SRE troubleshooting](https://sre.google/sre-book/effective-troubleshooting/), [SLO implementation](https://sre.google/workbook/implementing-slos/) | Controlled hypotheses and user-centered indicators support diagnosis and operations. Freeze expected behavior, distinguish fixture/recovery intervention, and measure user journeys separately from accepted API requests and model quality. |
| E25 | [WCAG 2.2](https://www.w3.org/TR/WCAG22/) | Accessibility is a testable product requirement across keyboard, focus, errors, status and authentication. AEP selects Level AA for delivered critical journeys; existing synthetic preview checks are useful but not conformance certification. |
| E26 | [NVIDIA DCGM diagnostics](https://docs.nvidia.com/datacenter/dcgm/latest/user-guide/dcgm-diagnostics.html), [DCGM health checks](https://docs.nvidia.com/datacenter/dcgm/latest/user-guide/feature-overview.html) | Active diagnostics are invasive and require exclusive GPU access; the documented NCCL plugin tests single-node communication. Retain passive-first support triage and exact authorization for active trials. A passing local diagnostic cannot establish multi-node fabric or application correctness. |

## Assessment and limits

The reviewed evidence supports the existing architecture: deterministic authority
and durability around bounded agent work, dedicated trusted runtime Pods,
separate untrusted execution, current source authorization, and domain-owned
external effects. It does not justify replacing the fixed stack or introducing
another scheduler, graph engine, model supervisor or compatibility shim.

The final review found specification gaps in resource wire contracts, stale
runtime topology text, hook attempt/retry identity, total graph bounds and
implementation-entry evidence. Those are corrected in edition 1.32. Provider
restrictions sharpen deployment gates rather than being hidden behind defaults.

The [scope review](../reviews/final-design-review-2026-11-08.md) maps every behavior
document and the surrounding plans/catalogs to decisions and qualification.
The [readiness register](../design-readiness.json) assigns remaining measured
inputs to existing delivery owners. No source here establishes actual quotas,
node settings, credential eligibility, model quality, 10,000-agent capacity,
RPO/RTO, legal immutability or live implementation correctness. Exact versions
and cloud capabilities must be rechecked when freezing the implementation release.

## Native delivery evidence amendment — 9 November 2026

| ID | Evidence | Decision boundary |
| --- | --- | --- |
| E31 | [Git and registry evidence](git-and-registry-integrations-2026-11-09.md): current GitHub/GitLab/Bitbucket, OCI, Helm, BuildKit and Nebius documentation plus local skill inspection. | Typed native connections, AEP-hosted builds and verified publication; exact provider and restricted builder profiles remain unqualified. |

## Web UI evidence amendment — 13 November 2026

| ID | Evidence | Decision boundary |
| --- | --- | --- |
| E32 | [Web UI research](web-ui-2026-11-13.md): original React/Router/Query/Vite, shadcn/Base UI/Tailwind, AG-UI/assistant-ui, Microsoft HAX, W3C/WHATWG, OWASP and Playwright sources. | Complete experience/stack, case-free Run projections and explicit browser qualification; target fitness remains unmeasured. |

## Implementation-entry evidence amendment — 16 November 2026

| ID | Evidence | Decision boundary |
| --- | --- | --- |
| E33 | [Implementation-readiness research](implementation-readiness-2026-11-16.md): current OpenAI, Temporal, PostgreSQL, OIDC, Kubernetes, BuildKit and Nebius sources plus local contract review. | Retain fixed architecture; close standalone authorization resume and shared control/profile gaps. Investigate builder and registry feasibility early without advancing runtime qualification. |

## Cloud workspace evidence amendment — 20 November 2026

| ID | Evidence | Decision boundary |
| --- | --- | --- |
| E34 | [Cloud workspace research](cloud-workspaces-2026-11-20.md): local product/runtime/API gap analysis and original Temporal, Kubernetes, Nebius, Development Containers, Anthropic, Google, Microsoft, OpenID and OWASP sources. | Persistent user workspaces, accepted specifications, finite offline grants and user schedules/email; wire materialization and provider/identity/runtime proof remain pending. |

## Workspace tools and agent authoring evidence — 20 November 2026

| ID | Evidence | Decision boundary |
| --- | --- | --- |
| E35 | [Workspace/tools/UI research](workspace-tools-and-boundaries-2026-11-20.md): selected MCP revision, Agent Skills, Claude hooks/projects, GitHub/GitLab environments, gVisor, Nebius CSI, Microsoft/Google authoring, OpenAI reasoning settings and W3C forms. | Agent-first setup; durable workspace versus disposable sandbox; exact tool assignments and supported model controls. Formal materialization, usability and runtime proof remain pending. |

## Prompt-prefix caching evidence — 21 November 2026

| ID | Evidence | Decision boundary |
| --- | --- | --- |
| E36 | [Provider caching research](prompt-caching-2026-11-21.md): official Token Factory, OpenAI, Claude and Gemini cache/API documentation plus current local schema/compiler/selection/accounting contracts. | Provider-aware user options and defaults, stable authorized prefixes, signed settings, disjoint usage and exact-provider promotion. Common schemas materialized; runtime/native adapter/browser evidence remains open. |

## Built-in specialist evidence — 21 November 2026

| ID | Evidence | Decision boundary |
| --- | --- | --- |
| E37 | [Specialist research](builtin-specialist-agents-2026-11-21.md): original Cynefin/RPD/Simon and ReAct/Reflexion/ToT/LATS/judge sources, official TypeSafe/vLLM/Token Factory evidence and current local contracts. | Three optional specialist templates, provider-led configuration, independent per-agent models and bounded evidence-based methods. Formal wires, model fit, calibration and runtime gains remain unqualified. |
