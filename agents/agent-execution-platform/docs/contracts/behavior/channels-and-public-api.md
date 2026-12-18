# Channels and public API

> Active design revision 2026-11-25. Runtime qualification remains not-run.
> ASA/AEP ownership amendment: 2026-12-04.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../system-design.md). Conflicting definitions are validation defects, not an invitation to choose one.

## Contents

- [API architecture and transport](#api-architecture-and-transport)
  - [Validation, errors and resource bounds](#validation-errors-and-resource-bounds)
  - [Retry identity and asynchronous outcomes](#retry-identity-and-asynchronous-outcomes)
  - [Selected internal runtime request admission](#selected-internal-runtime-request-admission)
  - [Browser authentication lifecycle](#browser-authentication-lifecycle)
- [Slack entry point](#slack-entry-point)
- [Slack admission](#slack-admission)
  - [Provider envelope and normalized admission](#provider-envelope-and-normalized-admission)
- [Autonomous request flow](#autonomous-request-flow)
- [Jira ownership and deduplication](#jira-ownership-and-deduplication)
- [Two distinct paths](#two-distinct-paths)
- [Publish hints only after durable commit](#publish-hints-only-after-durable-commit)
- [SSE correctness](#sse-correctness)
- [Durable Slack and Jira notifications](#durable-slack-and-jira-notifications)
- [Interface contracts](#interface-contracts)
  - [Resource browsing and memory governance](#resource-browsing-and-memory-governance)
  - [Conversation reload and approval details](#conversation-reload-and-approval-details)
- [Event envelope](#event-envelope)
- [User experience](#user-experience)
  - [Accessibility and outcome clarity](#accessibility-and-outcome-clarity)
- [Capability administration extension](#capability-administration-extension)
- [Explicit steering and deterministic service effects](#explicit-steering-and-deterministic-service-effects)
- [Domain delegation and memory receipts](#domain-delegation-and-memory-receipts)
- [Human identity and session integration](#human-identity-and-session-integration)
- [Task permission review](#task-permission-review)
- [Explicit tenant and project selection](#explicit-tenant-and-project-selection)
- [Slack DM project selection](#slack-dm-project-selection)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Hierarchical IAM and model configuration API](#hierarchical-iam-and-model-configuration-api)
- [Web workspace integration — edition 1.35](#web-workspace-integration--edition-135)
- [Case-local notification original and inbox](#case-local-notification-original-and-inbox)

## API architecture and transport

The [ASA/AEP boundary](asa-aep-api-boundary.md) assigns the existing `/v1/cases`
family to ASA and project `/agents` and `/runs` families to AEP. Support WebUI
calls ASA; Agent Execution WebUI and the authorized ASA backend call AEP. These
are separate business/API owners within the shared deployment, not new route
aliases or separate gateways, databases or ledgers. Ticket intake and reopen
persist their CaseWorkflow commands without a Run; ordinary contribution does
not implicitly provision agents. Missing execution capacity or selection blocks
investigation while leaving valid ticket operations available.

FastAPI/Pydantic remains **Required** for the typed Python API. Keep transport adapters thin: authenticate, enforce bounds, validate, call the deterministic owning domain, and serialize its receipt or authorized view. Shared domain modules own transactions and policy; HTTP handlers do not implement a second workflow or start durable work through process-local background tasks. PostgreSQL admission/outbox and Temporal remain **Required** for durable commands. SSE remains **Required** for server-to-browser progress. Redis hints are **Conditional** acceleration after qualification. A new API gateway product, GraphQL, gRPC, WebSocket progress channel, extra queue, and public machine-token flow are **Deferred** without a demonstrated consumer or isolation requirement. Preserve the existing AI runtime and provider infrastructure decisions.

OpenAPI `x-surface`, `x-owner`, `x-allowed-callers` and operation-level `servers` are implementation constraints. Example servers are placeholders. The public listener mounts only `/auth/*` and `/v1/*`; the isolated Slack listener mounts only `/slack/events`. Task-control, effect-control, model-control, model-data and deployment-control listeners remain private and have separate route/identity allowlists. Route availability follows the component capability dependencies: core case admission can be ready while knowledge, effects or object-download capability is explicitly unavailable. They may share code, but a public proxy must not forward `/internal/*`, expose their docs, or trust client-supplied identity/forwarding headers. Trust forwarding headers only from configured ingress peers; validate Host and configured HTTPS origin. Network isolation complements application authorization.

A valid workload certificate proves identity, not permission to allocate tasks, dispatch actions or activate configuration. Match each operation's allowed service role plus current tenant/task/coordinator instance/incarnation/lease/epoch/recovery binding or deployment authority. Runner mTLS credentials admit only the runner routes declared in OpenAPI; the model bearer admits only the model-data route. Model receipt/cancel uses trusted controller/worker mTLS. Path/body identities must agree. Browser sessions never authorize internal routes.

ASA uses a distinct registered `asa-service` identity on a private listener that
requires client certificates throughout. Its operation allowlist reaches the
same AEP handlers as the browser listener, with separate authentication adapters;
no optional-certificate or identity-header fallback is permitted. The existing
deployment-control registrar registers externally supplied approved-CA
certificates through protected operator enrollment/revocation; it is not a CA.
Its closed ASA variant binds tenant/project, audience, operation, configuration,
generation and finite lifetime. Lifecycle-job identity alone does not qualify.
Current registration and stored invocation authority are rechecked on every
request, including a reused connection and receipt replay. The service grant
allows only admitted support Runs and approved definition metadata, not authoring.

All public data and error responses use `Cache-Control: no-store`; frontend in-memory query caches are keyed by principal/tenant/application-project and cleared on logout, tenant switch and revocation. No shared HTTP cache or service worker stores protected API responses. Search POST requires the same session/CSRF checks as other browser POSTs, although it creates no business command. Do not infer an external service-account API from the browser session routes.

### Validation, errors and resource bounds

Application-owned JSON rejects unknown properties, duplicate members, invalid encodings, non-finite/unsupported numbers, and coercion of strings or booleans into integer identity/version fields. Validate bounded body bytes, headers, nesting, query length and collections before expensive work. Raw Slack envelopes and signed model wire schemas are explicitly provider-owned exceptions; normalized application objects remain strict. Unsupported content type is `415`, oversized content `413`, malformed JSON `400`, and schema/domain-input rejection `422`. Unknown query parameters fail except the explicitly qualified provider callback parameters. Method/content negotiation failures are `405`/`406`.

Application failures use the existing `Error` definition as [RFC 9457 Problem Details](https://www.rfc-editor.org/rfc/rfc9457.html) with `application/problem+json`. `type` is `urn:agent-execution-platform:problem:<code>`; OpenAPI binds permitted codes to HTTP status. `status` equals the actual response. Stable `title`, safe optional `detail`, bounded pointer/code violations and server-issued correlation are the only diagnostic output. Never echo rejected values, prompts, cookies, provider errors, SQL or stack traces. Override FastAPI request-validation, HTTP and unhandled-error handlers to enforce this contract; response validation failures are sanitized `500`, never successful partial output. [FastAPI error handling](https://fastapi.tiangolo.com/tutorial/handling-errors/)

Use `401` for absent/expired authentication, `403` for a known denied operation and `404` for absent or invisible objects without revealing cross-tenant existence. Include a route-appropriate `WWW-Authenticate` challenge on `401`. Stale versions, sealed generations and immutable identity conflicts are `409`; expired retained identities are `410`. `429` means caller quota/admission limit; `503` means service overload or required dependency unavailable. Supply bounded integer-seconds `Retry-After` when retry is safe. The client must not retry an ambiguous mutation with a fresh key or treat `Retry-After` as an effect grant. Unexpected server failures are `500` with safe correlation. Platform failures before the application may lack a Problem body; clients handle status/transport failure without trusting HTML as API data. [HTTP semantics](https://www.rfc-editor.org/rfc/rfc9110.html)

`DeploymentProfile.spec.api_limits` contains finite byte/depth/request/SSE/download/cursor/retry-window caps. Preflight checks them against proxy limits, event retention, receipt/recovery windows and reserved capacity. Request timeout stops waiting, not accepted work; workflow deadlines remain separately bounded. Separate search, streaming and download admission from command/cancel/reconciliation capacity. SSE uses bounded buffers, heartbeat comments and ingress no-buffer settings; max idle time exceeds the heartbeat interval. No database transaction/connection is held for the duration of a stream or external call.

### Retry identity and asynchronous outcomes

`Idempotency-Key` is the sole HTTP retry identity; the body `client_request_id` alias is removed. Clients create an unpredictable key per logical mutation and keep it for bounded retries. Scope the database uniqueness key to authenticated tenant, principal/workload, operation ID and canonical target path. Resolve/encode path IDs once and reject ambiguous paths. The digest covers operation, target and [RFC 8785 canonical JSON](https://www.rfc-editor.org/rfc/rfc8785.html), including expected versions; omitted and explicit null remain distinct. Transport credentials, tracing and the retry key itself are excluded. Domain action/task/command IDs remain independent semantic deduplication keys.

Authenticate first, validate the bounded request, then look up the exact actor-scoped admission identity. Reauthorize an existing saved receipt under its current receipt policy before replay; for deletion this is independent of the now-hidden memory object. Only a new admission requires current target visibility and new-command preconditions. A unique admission row and domain receipt/outbox commit in the same transaction. Concurrent identical submissions serialize and return the original status/body/Location; different content conflicts. Resolve an existing committed retry before applying *new-command* stale/open-generation predicates, so a lost successful response remains retrievable after closure. Revoked users never receive a saved sensitive response. A duplicate does not extend deadlines, allocate a new workflow, consume another grant or dispatch another effect.

Return `Idempotency-Key-Expires-At` on successful mutation admission. This defines the finite automatic retry window, not permission to erase unresolved effects. Retain receipt/digest/tombstone through configured command/effect/restore replay windows; unresolved identities cannot expire into new work. Known expired same-key/same-digest identities return `410` with their original authorized status `Location`, including after a lost initial response; a changed digest remains `409`. This lookup does not admit work. Lawfully purged or indeterminate records require explicit unresolved/manual recovery, never automatic resubmission. After the retry window clients poll/reconcile and never automatically create a fresh key. Do not promise indefinite deduplication after lawful retention expiry.

`202` means committed acceptance, not completed work. Every such response has same-surface `Location` identifying its OpenAPI `x-status-operation`, plus a polling delay. Domain outcome reads return `200` even for rejected/expired requests because fetching the receipt succeeded. Do not use an unimplemented generic operation resource. Case commands use `/v1/commands/{id}`; private delegation commands use `/internal/v1/commands/{id}`; memory requests and activation jobs have their own status routes. Committed heartbeat/result/checkpoint/proposal ingress uses `200`; subsequent verification/execution remains separately observable. Polling and replaying admission do not repeat business work.

Case intake/reopen retain `202 CommandReceipt` without creating an AEP Run.
AgentDefinition and Run creation retain `201` and canonical resource `Location`;
definitions are inert configuration and a new Run may still be queued. Neither
status proves runtime readiness. Browser Run creation admits only `project_run`
with null support reference; only the admitted ASA workload may use
`support_agent` bound to its stored investigation command. Persist intent/outbox
before calling AEP, deduplicate that semantic identity there, and reconcile lost
replies without a new key or a direct database/scheduler bypass. Current human
lease, Case/source grants, service scope, budgets and cancellation fences remain
mandatory; a certificate never replaces execution authority.

### Selected internal runtime request admission

RuntimeRequestAdmission initially supports only create_access_project for
POST /v1/tenants/{tenant_id}/projects with the existing closed AccessProjectCreate
body. Validate bounded actual request bytes, method, path and content type before
SQL. Preserve browser activity through its existing separately committed owner.
The new component supplies no public ingress or generic receipt-writing authority.

Start a fresh transaction on the original enrollment owner's connection. Enter
foundation custody before source discovery. Acquire the tenant authorization row
directly FOR UPDATE before session/provider/principal locks and before later
lifecycle, enrollment and source locks; do not acquire SHARE and later upgrade it.
Authenticate current tenant.projects.create, session, Origin, CSRF and contract
identity. Continue the established lifecycle/enrollment order, lock all thirty source
relations, authenticate installation/platform originals and require genuine enrollment.

Capture the complete physical census. Acquire the existing idempotency lock for
tenant_id, principal_id, operation, target and retry_key, and revalidate current
authority after waits. Resolve an existing receipt before allocating a new project
identity or applying new-creation predicates. Invoke Domain.create_project only when
the receipt is absent.

For first admission, authenticate the new project, accepted provisioning receipt,
administrator group and membership, two bootstrap assignments and creation
audit/outbox. Also require the exact access_membership_revisions row for the new
tenant/project/group/requester with revision 1.

While holding the tenant write lock, capture its authorization revision before
creation and require the resulting value to equal that value plus one, exactly once.
The creation audit metadata must bind
previous_tenant_authorization_revision and tenant_authorization_revision to those
actual before/after values. Its project authorization metadata must bind bootstrap
0 to 1 and its affected_user_ids must identify the requester. The corresponding
outbox must carry the same event and metadata. Reject missing, wrong-scope or
mismatched membership-revision, tenant-fence, audit or outbox evidence.

The only allowed physical change within the thirty-source census is insertion of
the matching idempotency_requests row. Project, provisioning, group, membership,
membership-revision, assignment, tenant-fence and access audit/outbox records remain
outside this charged census. Their mandatory authentication does not claim their
bytes are charged. Account source metadata separately through its existing owner;
preserve complete physical delta equality, positive byte charging, the 4,096-row
and 64-MiB limits and reserved closing capacity.

Commit all creation effects, the original HTTP receipt and one terminal source
admission/head together. The provisioning receipt remains accepted. Failure,
cancellation, expiry, failed revalidation or capacity refusal rolls back the command
effects, receipt and source metadata, with execution joined before custody release.

For exact replay, reauthorize the retained receipt and verify its historical source
admission and invariant creation references. Validate the retained creation audit
and its before/after correspondence; do not compare that historical tenant revision
with today's value or require current membership, project or provisioning state to
equal its initial state. Legitimate membership removal or later tenant revision
advances do not themselves invalidate authorized historical replay. Replay performs
no new project/bootstrap, receipt or source-accounting writes and incurs no new
charge. Preserve original status/body/Location, changed-digest 409 and expired
same-digest 410 behavior. Replay never restores a removed grant.

The internal packet preserves M71 guards and does not authorize ordinary runtime
receipt writes. Public routing requires separately selected protected ingress,
verified SQL visibility for every creation effect, genuine enrollment and native
qualification. Configuration-verification purpose and ASA observation confer no
generic runtime ingress authority.

The integrated source component distinguishes first-admission checks from
historical replay. Replay authenticates retained creation audit/outbox evidence
without comparing its historical permissions with today's catalog; current
authorization remains a separate mandatory check. Every original JSON revision,
including outbox revisions, requires an exact integer.

Retained component evidence contains 377 distinct passing controls: 330 unit
and 47 PostgreSQL cases. The SQL fixtures use synthetic prerequisites and Human
projections. Genuine original-owner atomic persistence, current-authority races,
actual commit cancellation, public ingress and installed qualification remain
unproven. See the runtime request source component delivery record in the design.

### Browser authentication lifecycle

`GET /auth/login` creates a short-lived single-use transaction bound to the initiating browser through a Secure, HttpOnly, SameSite=Lax transaction cookie, then redirects to the configured issuer authorization endpoint. Keep state, nonce and S256 verifier server-side. This browser binding prevents a stolen/forwarded state URL alone from logging another browser into the attacker's session. Callback requires state and exactly one of code or provider error, verifies the transaction/issuer/client/redirect/expiry and consumes it on success or denial. Validate a supplied issuer identifier against the qualified issuer. Provider denial creates no session; discard provider error descriptions and return a sanitized error. Successful callback rotates the session and redirects only to an allowlisted same-origin UI path. Logout requires origin/CSRF, revokes session and streams, clears session/transaction cookies and returns to that UI. Tokens, authorization codes and callback query strings never enter access logs. OIDC/PKCE qualification remains X-01/X-11/X-19. [OIDC Core](https://openid.net/specs/openid-connect-core-1_0.html), [OAuth security BCP](https://www.rfc-editor.org/rfc/rfc9700.html)

## Slack entry point

Create a dedicated Slack App named **Agent Execution Platform**, with display name **agent-execution-platform**. Initially support `@agent-execution-platform` in approved channels and direct messages. No human on-call routing service or preexisting support bot is required.

Use HTTPS Events API ingress with multiple gateway replicas. Expose only configured callbacks plus the separately authenticated Web/API surface. Socket Mode is a deployment alternative only if inbound HTTPS is unavailable and its distribution constraints are acceptable; it is not an additional simultaneous ingress path.

| Initial capability | Events/scopes |
| --- | --- |
| Explicit channel mentions | `app_mention`, `app_mentions:read` |
| Direct messages | `message.im`, `im:history` |
| Thread replies and status posts | `chat:write` |
| Unmentioned channel replies, slash commands, richer assistant APIs | Deferred; request additional permissions only when implemented. |

Ordinary channel follow-ups must mention the bot again in the bound thread. `app_mention` is not a subscription to every reply. A DM policy distinguishes new top-level requests from replies to an existing case; a user's entire DM history is not one incident. Timestamps such as `ts` and `thread_ts` remain strings. [Slack app mentions](https://docs.slack.dev/reference/events/app_mention/)

## Slack admission

- Verify the signature over original request bytes and check timestamp freshness using maintained Slack libraries.
- Resolve app, enterprise/workspace installation, actual user identity and approved channel. Slack delivery authenticity does not authorize access to a target system.
- Filter self/bot messages and unsupported event subtypes. Handle URL verification without creating a case.
- Deduplicate using installation identity and `event_id`; retries are successful no-ops after checking the committed inbox record.
- Commit the inbox and outbox before returning success. Ensure the selected Bolt/FastAPI integration cannot auto-ack before this transaction.
- Return within Slack's three-second deadline. On admission-store failure, return a retryable failure; never use Redis as a temporary substitute admission store.

Slack retries delivery failures, but retries are finite. Monitor admission outages and upstream subscription health. Recover gaps through authorized source reconciliation where available; initial minimal scopes do not guarantee arbitrary history backfill. [Slack Events API](https://docs.slack.dev/apis/events-api/), [Request verification](https://docs.slack.dev/authentication/verifying-requests-from-slack/)

Durable mapping: `(tenant_id, application_project_id, installation_id, channel_id, root_thread_ts)` → `case_id` → `jira_issue_id/key`, with `(case_id, case_generation)` → `workflow_binding_id` → `temporal_workflow_id`. Installation records normalize nullable enterprise/workspace fields so null uniqueness does not create duplicate bindings. Use tenant/project-qualified foreign keys for project-owned case/workflow records; installation and user-link records remain tenant-scoped.

### Provider envelope and normalized admission

`SlackEvent` discriminates `url_verification`, `event_callback` and `app_rate_limited`. Accept additive provider envelope fields after original-byte verification; `token` is ignored for authentication and not copied to logs/storage. Callback envelopes require app/event identities, timestamp and an inner typed event. Resolve enterprise/workspace installation from the signed envelope and current installation records; do not trust an arbitrary body tenant. Validate mention/DM-specific actor, channel, timestamp and text before recording the authenticated pending event. Construct strict SlackAdmission only after trusted project resolution. DM `message.im` is the subscription; its inner Slack event type is `message` and must have the qualified IM channel/subtype semantics. Unsupported inner events and self/bot messages receive a durable deduplicated ignored-event outcome, not a case. URL verification returns the exact challenge with no case transaction; rate-limit control updates bounded operational health without manufacturing an event ID or case. Unknown outer event types fail explicitly and require adapter qualification. [Slack Events API envelope](https://docs.slack.dev/apis/events-api/), [URL verification](https://docs.slack.dev/reference/events/url_verification/)

## Autonomous request flow

See the [system diagram](../system-design.md#diagram-3).

Redis is deliberately absent from the required path. It can accelerate reads or wake an SSE subscriber after the durable commit.

## Jira ownership and deduplication

The deterministic Jira integration creates the ticket under Temporal orchestration. The application case can exist before Jira creation while required fields are collected. Default behavior is one issue per new actionable case; follow-ups reuse it.

A private installation defines Jira project, issue/request type, required fields, allowed transitions and writer identity. Jira Software/generic issues and Jira Service Management customer requests have distinct API contracts. Use the matching adapter; the application must not invent an issue type or assume its service identity is an eligible licensed assignee. [Jira issue API](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/), [Jira Service Management requests](https://developer.atlassian.com/cloud/jira/service-desk/rest/api-group-request/)

`automation_owner: support-agent` is application ownership, not a fictional Jira account. Provision the shared service-principal-placeholder principal during authorized deployment; qualified MCP effects and source-read routes retain separate application authority, with purpose-scoped credentials where supported ([Identity and authentication decision](integrations-and-credentials.md#identity-and-authentication-decision)). Jira assignee behavior is deployment policy. The baseline supports creating issues, adding findings/comments, updating approved fields and performing configured transitions. Assignment, reporter impersonation, attachments and deletion are not granted by default.

Persist the create intent and stable case correlation before calling Jira. After an uncertain create, query supported remote correlation metadata and saved receipts before retrying. If reconciliation is inconclusive, mark the operation ambiguous rather than issuing another blind create. Posting findings and transitioning Jira also require fresh visibility, state and policy checks. Resolve the application case only on verified outcome; Jira synchronization can complete separately.

## Two distinct paths

| Path | Mechanism | Guarantee and recovery |
| --- | --- | --- |
| Browser live-update acceleration | PostgreSQL event projection → Redis Pub/Sub hint → API SSE reread | Hints may be lost. Reconnect and periodic catch-up read durable events. |
| Slack/Jira/user notification | PostgreSQL notification intent → Temporal → notification Activity → external API receipt | Durable attempt/reconciliation policy; no exactly-once SaaS claim. |

Redis Pub/Sub provides at-most-once delivery and no replay for a disconnected subscriber. Redis database numbers do not isolate Pub/Sub channels. Use deployment/tenant/application-project channel namespaces and channel ACLs as well as key ACLs. [Redis Pub/Sub](https://redis.io/docs/latest/develop/pubsub/)

## Publish hints only after durable commit

One transaction updates the case projection, appends a sanitized event and creates any required notification/outbox intents. A lightweight publisher then emits a small hint such as:

See the canonical [schema and fixtures](../README.md#schemas-and-fixtures).

The hint means “check the durable source.” It contains no full message, permission decision, tool command, approval token or sensitive evidence. A valid Redis connection does not make a hint trusted command input.

A failed hint publish is expendable and must not hold a business outbox row or Slack delivery hostage. Track independent destination outcomes; mark the hint attempt best-effort and rely on polling. Durable Temporal handoffs and external notifications retain their own retry state.

## SSE correctness

Each API replica subscribes for cases with connected authorized clients. Use a shared subscription connection per replica with local fan-out, bounded buffers and bounded subscription cardinality; do not create one Redis connection per browser. Reads route to the discovered primary initially.

On initial connection, subscribe first, then read the authorized durable snapshot/watermark from one primary database snapshot and drain committed events after that watermark or the supplied valid cursor; tolerate duplicated/buffered hints. On reconnect or Sentinel failover, resubscribe and immediately catch up. Periodically check active case cursors even without a hint; start with a jittered 5–15 second interval and batch checks to protect PostgreSQL. Tune this against connection counts and the UI freshness target.

The per-case event sequence must reflect commit order. Allocate it under the case row's transactional lock (or equivalent serialized case-event writer), and commit projection and event together. A plain global sequence allocated before commit is insufficient: a late-committing lower number could otherwise be skipped after a client advances its cursor.

SSE uses opaque `EventCursor`, bound to tenant, principal/visibility epoch, case, committed sequence, recovery generation and expiry. `GET case` returns `events_cursor` from the same primary snapshot as its projection. A browser may pass it in the initial `cursor` query parameter; native EventSource sends the latest received `id` in `Last-Event-ID` on reconnect, which takes precedence over the bootstrap query. Cursor values contain no credentials and confer no authority. [SSE transport specification](https://html.spec.whatwg.org/multipage/server-sent-events.html)

With no cursor, send `event: snapshot`, `data: Case` and `id: events_cursor` before draining later events. With a valid retained cursor, send every eligible committed event after it; each `id` is an opaque cursor, never the raw sequence. The data envelope retains the durable event ID/sequence for deduplication. An authentic but expired/retention-invalid/visibility-epoch/recovery-invalid cursor gets `event: reset_required` with `StreamReset` (reason and atomic Case snapshot), `id: snapshot.events_cursor`, then the server closes. The client closes the old EventSource, replaces its case projection, invalidates dependent lists/details and reconnects from the supplied cursor. The server repeats reset if necessary until it receives a current cursor. This represents lost replay explicitly; it never claims the snapshot reproduces removed historical events.

Malformed/tampered cursors return `400` before streaming; another principal/tenant/application-project/case cursor returns `404`. Full access revocation returns `401`/`404` before headers or closes an existing stream without protected reset data. The frontend rechecks session/case authorization after repeated connection errors and stops retrying denied access. Snapshot/reset controls are transport messages, never inserted into durable `Event` history. Heartbeat comments have no ID and cannot advance the cursor. After headers are sent, failures close the stream or use its typed control contract, never append a JSON HTTP error. Authorized sequence gaps caused by filtered events are not retention gaps; never include hidden event counts or content in control messages.

Authorization applies to connection establishment, every returned event and relevant policy/visibility changes. Close or reduce access when revoked; do not rely on the original connection's permission forever. Slow consumers get a bounded buffer and reconnect/catch-up, not unbounded API memory. A Pub/Sub message is never returned directly as protected content.

**Bound fan-out work:** per API replica/case, coalesce queued hints to the highest observed watermark with an initial maximum 100 ms scheduling delay. Keep at most one durable cursor-drain in flight per case; a higher watermark arriving during the read schedules another drain within the same bounded worker pool. Ignore already-observed watermarks and validate hint schema, tenant/application-project/case subscription and size. A hint never advances a client's durable cursor by itself. An untrusted inflated watermark cannot trigger an endless empty-read loop: read committed rows, bound rechecks, then return to periodic polling.

Batch polling metadata for active cases, then fetch bounded pages only where committed cursors advanced. Retain each client's cursor and replay every authorized event after it; coalescing hints must not coalesce away durable events. Shared fetches may share immutable IDs/cursor work, but protected materialization and output remain per effective authorization scope. Never multicast one user's authorized body to all viewers of the case. Reauthorize on each drain; enforce cursor-retention resets and slow-consumer disconnects as above. This reduces work toward one case/scope fetch per replica/batch rather than one query per browser per hint; multiple API replicas still incur separate work and that cost is measured. Separate subscription buffers and pools from request/fill I/O ([Deadlines, stampedes and fallback](cache-and-redis.md#deadlines-stampedes-and-fallback)). Targets and load bounds are R-P7/R-11.

## Durable Slack and Jira notifications

Persist `notification_id`, tenant/application-project/case/event ID, destination binding, message kind, payload/template revision, audience classification, expiry/coalescing policy and delivery state. Record attempts and returned external message IDs/timestamps separately. A unique identity such as `(case_id, event_id, destination, message_kind)` prevents duplicate local intent creation.

Temporal owns durable delivery and retry timers. **Every** notification intent, including one created by a case transition Activity, atomically creates an outbox start intent. The relay starts an independent top-level `NotificationWorkflow` with stable `notification/<opaque-id>` identity and explicit conflict/reuse policies from [Ordered commands, admission and Temporal handoff](workflows-and-effects.md#ordered-commands-admission-and-temporal-handoff). It is never a case Activity or lifetime-dependent child. Case completion/cancellation cannot discard its pending final message. The relay retries startup only; the delivery workflow owns provider retries, pacing and expiry. Do not add an independent PostgreSQL retry scheduler. A stored delivered/expired receipt prevents resending after retention, restart or recovery; an unresolved prior start is reconciled before re-creation.

Notification delivery is a separate authority class. A notifier uses its service identity and immutable notification intent, delivery expiry and current installation/audience entitlement; it does not acquire the canceled task's lease or execution grant. Cancellation suppresses obsolete progress but permits required cancellation, blocker and final-outcome messages without re-enabling investigation or remediation. Tenant security revocation, installation revocation, a global outbound freeze and the deployment recovery generation apply to **all** delivery. Each send still uses its own immutable effect ledger identity and remote-outcome reconciliation.

The notification Activity:

1. Reloads current installation, destination binding, audience policy and intent state.
2. Revalidates the full payload input lineage for the destination audience, then formats an eligible payload deterministically. If eligibility fails, use a fresh audience-clean derivation or a fixed content-free status/link ([Data and audience controls](security-and-governance.md#data-and-audience-controls)); redaction alone does not clear lineage. Routing uses stored channel/thread/issue identifiers, not model-generated destinations.
3. Acquires any required durable per-destination admission/serialization grant and honors provider limits.
4. Sends within a bounded timeout and records the receipt idempotently.
5. Classifies rate limits, revoked installations, permanent errors and unknown outcomes for Temporal.

For Slack, coalesce low-value progress updates and preserve meaningful blockers, input/approval requests and final outcomes. Respect `429` and `Retry-After`; provider guidance permits approximately one message per second per channel, with additional limits. A PostgreSQL-backed per-channel send gate enforces cross-replica pacing with Temporal-owned waits; test stale claims and late sends. Redis counters are optional early hints. [Slack rate limits](https://docs.slack.dev/apis/web-api/rate-limits/)

Before each send, validate the gate's current grant/expiry rather than sleeping on a stale reservation and then emitting a burst. Persist shared cooldowns from provider responses. Hold no database transaction open during network calls. Unknown send outcomes block duplicate replay for that intent until reconciliation or an explicit duplicate-tolerance decision; other eligible destinations may continue.

Delivery has a separate finite deadline: proposed 24 hours for required outcome/input messages; low-value progress may expire or coalesce earlier under a recorded policy. Expiry produces `delivery_expired` and an operator-visible receipt without changing the case outcome. Provider errors exhaust finite windows and end in delivered, suppressed, expired, permanently failed or reconciliation-required states.

Slack can accept a post before its response is lost. Reconcile using recorded identifiers and supported APIs where permissions allow. Minimal ingress scopes may not allow every history lookup; if outcome remains unknown, expose it to operators rather than promising exactly-once delivery. Never repeat a merge or remediation to regenerate a notification. Removed channels and revoked installations suspend delivery; case/evidence history remains durable.

## Interface contracts

| API | Contract |
| --- | --- |
| `POST /v1/cases` | Authenticated idempotent ticket intake; `202` returns Case/generation and command identity after commit, without a Run or execution reservation. |
| `GET /v1/cases/{id}` | Authorized read projection with version/freshness and delivery-sync status. |
| `POST /v1/cases/{id}/messages` | Durable contribution command, generation/expected objective version and ordered admission; no implicit execution or objective change. Closed generation has explicit outcome. |
| `GET /v1/commands/{id}` | Tenant-authorized durable receipt: received/applied/rejected/expired/reconciliation-required; distinguishes transport acknowledgment. |
| `POST /v1/cases/{id}/reopen` | `CaseControl` names the sealed predecessor; atomic ticket successor admission returns its new-generation `CommandReceipt` without a Run. Same Case/Jira binding and objective, current ticket authority and unchanged aggregate budget; no reuse of old execution grants. See [reopening](workflows-and-effects.md#explicit-reopening-across-generations). |
| `POST /v1/cases/{id}/cancel` | Commit cancel command and effect-admission fence atomically; returns receipt, pending cleanup and in-flight limitations. |
| `GET /v1/cases/{id}/events` | SSE with durable cursor, replay/reset behavior and ongoing ACL enforcement. |
| `GET /v1/cases/{id}/evidence`, `/hypotheses`, `/related`, `/artifacts` | Paginated, provenance-aware and source-authorized reads. |
| `GET /v1/cases/{id}/messages` | Retained authorized conversation, independent of SSE event retention. |
| `GET /v1/cases/{id}/actions` | Exact proposals, approval state, public execution/verification outcomes and reconciliation status. |
| `POST /v1/approvals/{id}/approve` or `/deny` | Authenticated decision against current immutable proposal; idempotent response. |
| `GET /v1/agent-tasks/{id}` | Durable task state, owner generation and last observed progress. |
| `POST /v1/knowledge/search` | Authorized bounded intent-routed query; schema-v4 pack with outcome/coverage, revision citations and manifest; no caller-supplied identity override or generic SQL/Cypher. |
| `GET /v1/memory/{id}` | Reauthorized memory version, provenance, validity and status. |
| `POST /v1/memory/{id}/corrections` | Versioned proposed replacement; independent MemoryRequestReceipt and status Location; no direct overwrite by an agent. |
| `POST /v1/memory/{id}/deletion-requests` | Atomic denial barrier plus independent retention/purge job and MemoryRequestReceipt. |
| `GET /v1/memory-requests/{id}` | Current authorized governance receipt, including post-deletion status. |
| `GET /v1/resources/{id}`, `/v1/artifacts/{id}/content` | Typed source-authorized detail and protected immutable download. |
| `POST /slack/events` | Signed, deduplicated durable admission. |
| Internal task result/heartbeat/configuration/action APIs | Workload-authenticated; task/binding/generation/epoch/schema checked; completion receipt + command/outbox atomic. |

Commands have explicit errors for invalid input, forbidden scope, stale version, rate/overload, transient dependency and unknown effect. Redis failure is not normally a command failure because commands do not depend on it. Cacheable read responses carry freshness; consequential command endpoints do not accept cached permission assertions.

Reopen `202`/`Location` identifies the successor's first command, not a receipt in
the sealed predecessor stream. Same-key retries return the original admission
after current access checks; different-key stale-generation requests return
`409`. The `case_reopened` event causes Case refetch and clears generation-bound
task/action/approval UI state. Preserve case-wide conversation/event cursors and
monotonic projection versions; historical delivery cannot overwrite current state.

### Resource browsing and memory governance

Resource lists use a stable keyset order `(created_sequence, opaque_resource_id)` and an authenticated opaque cursor bound to tenant/principal, case, resource kind, query/sort, visibility epoch, snapshot high watermark and expiry. `limit` is 1–100 (default 50). Do not use offset pagination or expose total counts of hidden records. A later page never includes records created beyond its high watermark; current authorization still filters every page/detail. Expired or changed-scope cursors return `410` and the client starts a fresh list. Deletion may remove items; the snapshot watermark is not a promise to preserve revoked content. Empty authorized pages may have a next cursor because scanning is bounded. Enforce response-byte and scan/deadline caps as well as item count.

Each `ResourceItem.resource_ref` resolves to the same-origin `/v1/resources/{id}` route. IDs identify tenant/application-project/case-bound governed resources, not arbitrary URLs. `ResourceDetail` discriminates evidence, hypothesis, related case and artifact; reauthorize the resource and every underlying source/lineage before returning its variant. Related-case visibility is independently checked. Artifacts expose governed metadata; `/v1/artifacts/{id}/content` streams the exact immutable object version after current lineage authorization, with attachment/no-store/nosniff headers, bounded bytes/time and sanitized filename. Never return an object-store credential or an unrevocable presigned URL. Range/resume is deferred: a retry is a fresh authorized bounded full download. Recheck authorization during bounded chunks; revocation or read failure terminates output and cannot recall bytes already delivered.

Memory correction and deletion use `MemoryCorrection` and `MemoryDeletion`; deletion cannot carry a replacement claim. `MemoryRequestReceipt` and `/v1/memory-requests/{id}` represent the independent `MEMORY-REQUEST` protocol. They do not borrow case/generation fields. Memory Service admission in memory_db atomically creates the top-level job/outbox; authorized deletion also commits the denial barrier and visibility epoch. Its receipt distinguishes `denial_committed`, `recovery_safe` and purge pending/completed/held. Only independent denial-journal durability sets recovery-safe. A post-purge receipt remains accessible to its currently authorized requester/curator under separate receipt policy and exposes no deleted claim. Correction publication still requires trusted curation and complete lineage.

Cancellation returns `CancellationReceipt`: the command receipt, committed cancellation generation/fence, observed cleanup flag and explicit warning that already-admitted effects may complete. `GET case` provides current cleanup/cancellation state; actions show reconciled effects. Acceptance never implies remote rollback or process quiescence.

### Conversation reload and approval details

`GET /v1/cases/{id}/messages` returns `ConversationPage` from durable application conversation records, not runtime observation history or SSE replay. Messages use a stable case-wide sequence across generations and immutable revision IDs. The authenticated page cursor follows the resource-list high-watermark rules; each page rechecks current source and derivation access. A deleted/redacted placeholder has null content and no resource links and is returned only when existence of that message is itself authorized. Otherwise omit it without exposing hidden counts. Retention does not guarantee that old content remains available.

Cold load first obtains the atomic Case snapshot and its event cursor, then loads conversation and connects the stream. Committed business-message application, public answer publication and governed revisions commit a `conversation_changed` event with the domain change. Received command admission alone publishes no applied conversation record or Event. The original immutable sequence-one input seed is stored privately at Case admission and is eligible for authorized conversation reads only after its create receipt is applied; its first revision identity is the canonical seed-record SHA-256. Subsequent applied ordinary messages use the next Case-wide conversation sequence. Case-bound ConversationMessage may have null run_id with positive generation; case-free messages require a non-null Run and null generation. See the [received-message storage contract](asa-aep-api-boundary.md#received-message-application-storage). The frontend invalidates/refetches conversation on that event, deduplicates by message/revision identity, and reloads it after `reset_required`. If a message page is older than the latest observed projection version, refetch; queue invalidations arriving during a page fetch so a late response cannot overwrite newer state. Event retention expiry never makes removed stream history the only source of retained conversation. Current revocation invalidates cached pages and suppresses protected content immediately.

`ActionView.preview` is the deterministic, immutable `ActionPreview` built from the registered template and exact proposal inputs. It exposes resolved targets, readable expected-state summaries and exact state digests, precondition and acceptance-criterion definitions, intended effect, impact, rollback plan, applicable base/head/integration binding with governed review-artifact IDs, and the complete diagnostic experiment when present. Persist those exact bytes and `preview_digest` before admitting a proposal; `proposal_digest` covers that digest in addition to all existing action fields. The preview's target/criterion/template/review/experiment bindings must equal the authoritative manifests and proposal, and criteria cannot be omitted. The browser renders this preview as inert escaped data. Required inaccessible or stale underlying detail denies substantive preview/approval; never silently redact execution-critical facts and approve a different view. Changes to the preview or execution inputs create a new proposal and invalidate old approval.

`ActionView.outcome` is a current, authorized public projection of durable receipts, reconciliation, cleanup and independent checks. Its `execution_state` must match `ActionView.state`; `succeeded` records the external effect, while `verification_status: passed` requires every exact acceptance criterion to have independent passing evidence. Pending/not-run/failed/inconclusive checks remain visible. `checks` cannot omit a required criterion or accept the producing agent's claim as proof. `effect_id` and submission time persist for in-flight/unknown work, including after case cancellation; cancellation is not rollback. Result artifact IDs resolve through the existing authorized artifact routes. Internal reservations, reusable credentials and raw provider receipts are excluded. Reauthorize outcome lineage separately; unavailable evidence prevents a verified-success presentation.

Slack approval requests link to these Web details using ordinary text links. The existing session, CSRF, exact-digest/version and approver checks own the decision. `/slack/events` remains an Events API ingress, not an interactive-action endpoint. A future Slack-native decision flow requires a separately specified and qualified adapter; it is not silently implemented by treating message text or button values as authority.

## Event envelope

Durable user-visible events include case created, conversation changed, information requested, task started/interrupted, evidence collected, hypothesis proposed/rejected, cause validated, action proposed/approved/blocked, PR created/reviewed/merged, verification completed, case resolved/unresolved/canceled and notification status changes.

The envelope contains schema version, event ID, tenant/application-project/case IDs, committed case sequence, event type, observation/commit timestamps, actor classification, correlation/causation IDs, projection version and a redacted payload. It is independent of Responses wire events. High-volume token deltas remain ephemeral; only meaningful progress and outcomes enter the durable product event log.

## User experience

The Web workspace shows conversation, case phase, source freshness, evidence, topology, competing hypotheses, actions, approvals, PR state, verification and audit/artifacts. Show “waiting for input,” “waiting for approval,” “delivery delayed,” “evidence incomplete” and “reconciliation required” explicitly.

Slack posts acceptance with a case/Jira reference once available, useful stage changes, focused clarification questions, action gates and final verified outcomes. Avoid raw tool streams. Status reads do not automatically start a new agent investigation. Show retrieved memories with source links, verification date, historical applicability, and correction/report controls; display the checkpoint reconstruction outcome and any lost uncommitted evidence.

If enabling Slack's native agent UI, use the current `features.agent_view` contract for new apps and include its required description. Basic mentions/DMs plus `chat.postMessage` suffice initially; richer status/prompts require their additional scopes and tests. The public repository provides a generic manifest template; its actual request URL and installation configuration belong to the private deployment. [Slack manifest](https://docs.slack.dev/reference/app-manifest/)

### Accessibility and outcome clarity

The delivered critical journeys target WCAG 2.2 Level AA: sign-in, tenant/project
selection, agent/Run creation, permissions/approval, cancellation, result review,
model/credential setup and tool installation. Use semantic names/roles, keyboard
operation and visible focus, managed dialog focus/return, accessible validation
and status announcements, contrast/zoom/reflow and accessible authentication.
Never rely on color alone. Preserve input on recoverable errors without retaining
secrets; show durable acceptance, pending work, partial results and unknown effects
as distinct states. Test actual backend authorization and secret redaction in
addition to visual/keyboard behavior. ADM-23, IAM-18, EX-05 and AEP-11 own the
journeys; automated preview checks do not establish full accessibility conformance.
[WCAG 2.2](https://www.w3.org/TR/WCAG22/).

## Capability administration extension

See the [capability contract](capability-registration-and-configuration.md) for typed admitted definitions, administrator-only configuration APIs, credential-bound fixed probes, Git review publishers, ordered lifecycle activation and current revocation fences. These reuse this component’s existing authority and credential/recovery rules. Agent-facing tools never include administration operations.

## Explicit steering and deterministic service effects

`POST /v1/cases/{id}/steer` accepts CaseSteer, uses session/CSRF and API-IDEMPOTENCY, and returns the durable CommandReceipt with the existing same-surface status Location. The 202 boundary includes the committed old-revision fence, not completion of the replacement task. The frontend exposes pending steering, blocked reconciliation and the applied objective revision through command/case status. `Case.steering` is required and nullable: null means no steering has been admitted; otherwise it retains the latest admitted `WorkSteeringState` with command ID, pending/blocked/applied/canceled state, original objective revision, optional applied revision and the committed old-revision fence. Cold load and SSE snapshot/reset let the initiating user discover their existing command status route from this projection even if the POST response was lost. Other authorized viewers observe the safe Case steering projection; they cannot poll another actor’s command receipt. Admission and each transition commit the projection/version and `steering_changed` event together. The client invalidates/refetches Case and, only for the initiating user, the referenced command, rejecting older projection versions from delayed fetches.

Pending/blocked/canceled steering keeps the original objective revision and has no applied revision. Applied steering records exactly the next revision, matching Case.objective_revision. Cancellation before application changes pending/blocked steering to canceled and never removes the old fence; cancellation after application leaves the historical applied steering entry intact and changes ordinary case cancellation state. The next admitted steer replaces the projection from the then-current objective; pre-admission 409/422 failures cannot replace it. Blocked reconciliation remains visible until an authorized transition resolves it. Stale expected revision or conflicting pending steer returns the existing 409 conflict contract. `messages` remains informational; neither Slack text nor a model classifier turns it into authority to replace a running objective. Slack links to the authenticated steering form.

Routine Jira, notification and configuration-review writes use the [service-owned effect contract](workflows-and-effects.md#service-owned-effect-authority). Initial Jira creation does not require an agent task. Cancellation final delivery does not reuse an expired task lease. Current audience, installation and recovery authority still apply; unknown remote acceptance never causes blind resubmission.

## Domain delegation and memory receipts

Browser memory routes are application facades over Memory Service authority. The Memory Service commits idempotency, request receipt, denial barrier, visibility epoch and outbox locally in memory_db. The facade acknowledges only the durable owner receipt and reconciles ambiguous forwarding; an application-only commit is not Memory admission. Existing matching retries and GET memory-requests authorize the receipt owner/governance scope independently of content visibility, returning sanitized status after deletion. New correction/deletion requests still require current target/revision and governance permission.

The facade forwards to `POST /internal/v1/memory/{id}/corrections`, `POST /internal/v1/memory/{id}/deletion-requests` and `GET /internal/v1/memory/requests/{id}`. These Memory-owned private operations admit only the API workload plus authenticated requester/governance delegation; they reuse MemoryCorrection, MemoryDeletion and MemoryRequestReceipt. The facade maps status Location to its public same-origin receipt route, retaining the immutable owner receipt. Memory read/submission MCP profiles have no governance grant. Forwarding preserves the authenticated principal/tenant/application-project, exact target and stable owner-scoped idempotency key; a retry must not acquire a new identity at the domain boundary.

External contributors use the dedicated submission MCP profile; direct private APIs enforce the same authority. No supplied case_id, tenant_id, verification flag, lineage assertion or idempotency key grants access. Application, Knowledge and Memory evidence-owner checks are workload-only APIs with delegated scope bindings and nonreusable current-authority decisions.

## Human identity and session integration

[Human access and federation](human-access-and-federation.md) owns tenant selection, JIT users, local operator password/MFA, pending access, permissions and finite identity leases. `GET /auth/login?tenant=<slug>&connection_id=<connection>` binds the selected active connection to its browser transaction; the same callback dispatches by trusted ordinary/test purpose. Local login uses restricted preauthentication cookie/origin/CSRF and cannot obtain a session before both factors. Pending users receive only their own session/status/logout and bounded own-channel pairing; pairing grants no business access. `SessionView` exposes tenant/principal IDs, effective permissions, access state, authorization revision and reauthentication deadline; remove the old generic capabilities field.

Platform tenant administration and tenant identity/access operations are separate OpenAPI routes. Cross-check path/body/session/receipt/cursor ownership on all operations. Tenant capability facades are a finite allowlist of existing deterministic owners, never an arbitrary proxy. Their status links/Location values remain on the tenant surface. Credential bodies bypass generic persistence; only scoped metadata and receipts are stored. Protected errors remain RFC 9457 and no-store.

`Run.authorization`, `Case.authorization` and `TaskView.authorization` share `WorkAuthorizationState` and carry safe human authorization status, including block revision and lease expiry. `Case.authorization` is also null before admitted execution; a null value does not itself establish service authority. `authorization_changed` is a durable projection event. Cold loads and SSE both discover paused work; the frontend clears protected caches on revocation/tenant/session changes. `POST /v1/cases/{id}/resume-authorization` admits the explicit original-user command using existing receipt/outbox/idempotency contracts. Standalone Runs use the project-scoped Run resume-authorization route with expected objective/block/cancellation revisions. Both entry points use the [shared semantic claim and application protocol](human-access-and-federation.md#explicit-work-reauthorization); Run and Case projections share current authority. Run steering projects `WorkSteeringState` and uses the same pending-fence/drain/apply ordering. No automatic login-triggered resume. Ordinary logout closes browser sessions; user-initiated work remains separately bounded by its nonrenewing identity lease unless explicitly canceled or revoked.

Slack intake additionally requires an already verified installation/user-to-tenant-user link and current human access/freshness. No automatic email linking or Slack role bypass. Unlinked/stale users receive only a safe organization sign-in instruction under the notification service's current audience policy.

The [human channel-pairing contract](human-access-and-federation.md#existing-slack-channel-identity) uses exact direct-message commands and an opaque server-issued login continuation through existing signed Slack Events API. Self-pairing never grants a role. Command-receipt reads reauthorize their immutable originating operation and actor, allowing Approver-only/cancel-only callers to observe their own accepted commands without case.read.

## Task permission review

GET /v1/agent-tasks/{id}/permissions returns the currently authorized manifest,
assessment, sanitized lease and eligible purpose-specific approval challenges
with exact proposal digest, version and expiry. Use existing Web
approval POSTs; the stored approval purpose controls independent task, upstream
provisioning or evidence authority. Approver-only access never grants case/data
access. The private task proposal route is control-only and cannot dispatch.
Private lease status/reconciliation excludes runners and uses independently
authorized exact cleanup intent. See [task permissions](task-permissions-and-sandboxing.md).

## Explicit tenant and project selection

[Project APIs](../openapi.json) expose tenant-scoped creation and project lifecycle receipts, project-owned groups and scoped role assignments. ProjectCreator admits creation; ProjectAdministrator manages its own groups and allowed project grants. Resource routes derive stored project ownership; create/list operations require application_project_id and fail when absent. SessionView separates governance_permissions from an optional explicitly selected project_permissions projection.

Login requires connection_id and uses `/auth/callback/{connection_id}`; there is no default provider or old callback alias. The tenant login page renders active connection IDs/display labels server-side before starting a browser-bound transaction. Project/tenant selectors never confer permission. Slack installations bind tenant, configured channels bind project, direct messages require authenticated project choice and case threads retain stored ownership. See [federation](human-access-and-federation.md) and [projects](tenancy-and-projects.md).

## Slack DM project selection

An authenticated original DM starting a new case is first committed as a tenant-bound pending event. This is transport receipt, not business admission. Resolve its existing HumanChannelLink; require a current user lease before creating a SlackProjectSelection with immutable tenant, internal user, installation, Slack subject/channel, provider event ID and digest of the protected pending message. Its lifetime is five minutes. Ordinary approved channels use their configured project; existing case threads use their stored project and cannot be reassigned.

The deterministic Slack adapter sends the originating DM a private same-origin link `/slack/project-selection/<opaque-id>`. The opaque ID has at least 256 random bits and is not bearer authority. Redact it from logs/referrers. The authenticated browser calls GET `/v1/session/slack-project-selections/{id}`; only that linked tenant user can read the minimal receipt. Forwarded links disclose no message or identity. The page lists only currently authorized projects and requires explicit selection; browser current-project state is never an admission input.

POST to the same resource submits SlackProjectSelectionCommand with project and expected revision, normal session/CSRF and idempotency controls. Recheck exact pending event/message, current channel link, human lease, project state, `chat.use` and ticket/source policy. Selecting a project admits ticket intake only; it requires no `task.start` and grants no investigation authority. Atomically consume the selection, record its project and normalized SlackAdmission, and enqueue the existing case-intake outbox. A committed identical retry reauthorizes and returns the same selection receipt; the existing intake outbox creates the case and subsequent Slack response; competing project choices or changed messages conflict. Do not hold a network call under the transaction.

SlackAdmission carries application_project_id, project_resolution and a selection ID only for dm_selection. Existing-case and channel-mapping resolutions carry null selection IDs and verify their authoritative owner. The transport event inbox deduplicates installation/event before project selection; the business-admission identity adds the resolved project without admitting the event twice. An expired selection never admits automatically; a fresh signed resend creates a new pending event. Delete expired selection payloads under existing inbox retention and keep only required safe receipts. Reauthentication alone does not consume a selection or resume a task.

## Distributed Run and extension alignment

Scoped Run and extension routes are authoritative in OpenAPI. Project Runs never require a case ID. Upload, list, receipt, activation and lifecycle operations recheck current permission and scope; installation is self-service and survives browser closure.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Hierarchical IAM and model configuration API

Edition 1.29 [IAM](identity-and-access-management.md) owns group-based scope and the complete permission matrix. OpenAPI maps individual management operations; configuration changes additionally enforce IAM-ADMINISTRATION over the trusted typed diff. Originating-operation receipt routes recheck actor, scope and current operation/category grants; no empty static grant is an unconditional allow. The separate project model-configuration collection supplies strict draft/revision/credential/validate/probe/review/activate/status records. Credential ingress remains write-only and metadata-only for idempotency. Every async response links its same-surface status operation.

## Web workspace integration — edition 1.35

[Web UI and agent workspace](web-ui.md) owns the complete experience and
[Run API mapping](web-ui.md#state-api-and-streaming-contract). Case-specific
conversation/event descriptions above remain case-scoped. General Run streams
use RunEvent/RunStreamReset and their own commit sequence; the same underlying
conversation/action/resource identities are projected without copied effects.
`ResourceDetail.case_id` is nullable for standalone evidence/hypothesis/artifact;
related-case detail still requires case ownership. Direct resource/content reads
resolve stored ownership and current source rights; project.runs.read never
bypasses case.read for case-linked content.

Additional Run input has immutable message/receipt/outbox admission, independent
safe-boundary application and a status route. It cannot replace a steering
command, grant permission or reset budgets. Retain actor/admission identity and
apply accepted inputs in committed message order; cancellation, terminal Run,
objective revision change and revocation reject/supersede ineligible input.
Initial Run admission also retains its objective as the first human message.
Attention exposes only currently entitled items, with generic approval summaries
and null Run reference for an approver who lacks surrounding Run access.

An independently eligible approver without Run/case read obtains mandatory review
artifacts through `/v1/actions/{id}/review-artifacts/{artifact_id}/content`, bound
to exact proposal/preview digests and current preview membership. This is a
narrow pending-review download, not ambient resource access; source/lineage and
bounded chunk authorization remain mandatory. After eligibility ends, this
route denies access; ordinary artifact access still requires its own rights.

## Case-local notification original and inbox

Select a genuine retrievable Case-local inbox using the original captured output
audience. Callers and models cannot supply destination, policy or audience. The existing
authenticated Cases.produce transaction creates one immutable canonical original, at
most 16 KiB, after intake insertion and before final current registration, source and
deadline rechecks. Bind tenant, project, Case, generation, workflow, initial command and
canonical input digest, registration, release, recovery, source and audience, plus fixed
destination/policy/template identities and digests. Reference the retained audience
bytes rather than copying or widening them.

The selected case-terminal-inbox-v1 policy requires final-outcome notification, no
coalescing, and expiry exactly twenty-four hours after the terminal Event commit
timestamp. The fixed content-free template is "Case {case_id} ended unresolved." with
initial_create_rejected or initial_create_expired reasons. Future terminal sealing
atomically commits projection, Event, notification intent, independent
NotificationWorkflow start outbox, closed marker and a separate seal receipt. Replay
preserves immutable identities and expiry. Delivery requires an independently
authenticated Activity committing the inbox item and delivery receipt: an outbox or
workflow start is not delivery, and durable availability is not human acknowledgment or
external delivery.

Future GET /v1/cases/{case_id}/notifications requires current case.read, Cases.access,
current source/audience entitlement and membership in the originally captured audience.
Ownership cannot expand it. Bind the cursor to scope; default page size is twenty,
maximum one hundred, with a 64-KiB response and private/no-store caching. Retain inbox
history with Case history; notification expiry does not delete it. An independent
service identity and workflow registration are required; the seal peer or a canceled
task lease is insufficient.

The first terminal profile is generation-one rejected or expired initial creation with a
drained accepted stream, actual intake/command/input and negative final receipt.
Preserve the original negative projection version and counters at zero, with no applied
initial projection/Event. A later unresolved terminal receipt never replaces that
negative original. All Case commands must have null Run bindings and no extra workflow
binding. Project-wide zero-work checks cover task_permission_heads,
task_permission_records, task_permission_authorities, approvals, task_graph_contexts and
task_graph_revisions under fixed bounded census locks held through commit, with Case
fence before workflow binding. Both writer arrival orders require proof.

Ordinary principal-filtered FORCE RLS cannot establish project-wide absence. Terminal
sealing remains unavailable until a protected project-complete census owner and its
exact catalog are independently selected and qualified; another principal's graph rows
must cause refusal. The six unregistered task-context relations are explicitly absent in
this first catalog. Protected admission guards and the exact registered workflow build
must establish that no unaccounted Run or child producer exists. Unknown producers,
incomplete visibility, ambiguous associations, lock failure or catalog drift refuse;
source inspection is not a live census.

The separate protected terminal-census source component is integrated with 54
distinct retained controls: 50 native component, two native reference and two unit.
Its declared private wrapper proves scoped SQL mechanics, not the future genuine
seal entry, installed composition, producer admission or terminal delivery.
Ordinary registration and complete workflow qualification remain separate. See the
[component boundary](../../design.md#protected-case-terminal-census-component-delivery).

The first nine-path implementation is original production only:
notification_original_records.py, notification_original_sql.py,
notification_original_schema.py and notification_original_migration.py in cases, the
existing cases/service.py, one fixture, two unit modules and one backend integration
module. The authenticated Cases.produce owner invokes it. Deferred correspondence
enforces consistency and is not an issuer. Expose only unnumbered
migrate_case_notification_original(connection, runtime) and
verify_case_notification_original contributions. Root owns ordinary integration and
explicit storage-growth accounting; the fixed thirty-table source fingerprint is not
silently enlarged. No endpoint, notifier, terminal writer, ordinary allocation, backfill
or poller is included.

Require source-present/absent Case-create controls, immutable associations, wrong scope
and malformed records, post-wait authority/deadline changes, exact replay,
direct-sidecar refusal, deferred incomplete tuples, full rollback, independent catalog
verification and cleanup. External Slack/Jira delivery, successful initial creation,
cancellation, later generations, nonzero children, genuine enrollment and complete
workflows remain separately unqualified.

The original-only source/schema contribution is integrated with 272 passing
destination unit controls and eleven retained native catalog controls. Ten HTTP
controls stopped before Cases.produce at the ordinary M71 runtime idempotency-request
admission refusal, SQLSTATE 42501. Actual original production, replay, deferred
completeness and behavioral rollback remain unqualified. The contribution is
unnumbered; nested-savepoint production fails closed. No endpoint, terminal seal or
inbox delivery is qualified by this evidence. See the
[component boundary](../../design.md#case-notification-original-component-delivery).
