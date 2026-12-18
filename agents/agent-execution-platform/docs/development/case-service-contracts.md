# Case writer and service-policy contracts

This selected source contract completes the initial writer and first automatic
Case Jira policy decisions. The fixed SQL writer and private transport are
implemented with local fixture evidence; genuine positive delivery remains pending. It creates no approved issuer,
running worker, Temporal delivery or qualified Jira connection. Keep the original Case reader historical and non-authorizing.

## Implemented SQL boundary

The unnumbered catalog contribution installs the exact fixed authority and commit
functions and verifies their bodies, owners, privileges and service identities.
Independent review found no scoped findings. Retained checks cover 92 focused and
678 affected cases; 25 fixture resource sets were confirmed absent. Original failed
attempts remain retained. These are PostgreSQL fixture mechanics, with explicit
Case C10, current-publication and authentication prerequisites supplied by setup.
That SQL-only contribution did not establish transport or genuine publishers,
ordinary migration, signed installation or runtime qualification. Later transport
evidence is recorded below.

The transport must begin READ COMMITTED and set local lock, statement, transaction
and idle timeouts to 2, 5, 10 and 5 seconds before invoking the SQL function.
Setting statement_timeout inside an already running function does not bound that
enclosing statement. The writer also checks fresh database time after waits and
before returning for immediate commit. Preserve original RegistryBundle bytes;
the fixed canonical renderers cover only their declared record shapes.

## Dedicated initial writer

Expose `POST /internal/v1/cases/{id}/initial-create/commit`, operation ID
`commit_initial_create`, only on the mandatory-mTLS Case-application listener.
The closed body is at most 4 KiB and contains exactly `schema_version: 1`,
`command_id`, `workflow_binding_id`, `transition_sequence: 1` and
`decision_digest`. The path must identify the stored command's Case. Reject
browser credentials, forwarded peer headers, caller authority, outcome and
projection fields. Extract provenance from the actual verified TLS connection.

Extend the current closed `ApplicationServiceDatabaseBinding` with required
`case_initial_writer_role`, `case_initial_writer_secret_ref`,
`case_initial_writer_database_access: [application_db]` and
`case_initial_writer_pool_limit`. The pool limit is a positive safe integer.
Missing fields refuse; they never select another login. Retained historical
configurations remain historical, not an alternate current configuration path.

The existing dedicated-cluster provisioner creates this initial-writer service
login with restrictive attributes and application-only CONNECT. The current
binding also includes the separate inert `case_command_control` login. All
13 role names and all ten credential references and actual values are distinct.
Count all four service pools in declared capacity and real maintenance headroom.
Authenticate existing credentials without replacing passwords. Only the protected
backend receives this database credential. The Case worker retains its original
`asa-case-worker / asa-case-application / commit_initial_create` leaf and receives
no SQL credential. The C13 producer login remains preparation-only.

The fixed SQL closure receives schema USAGE and EXECUTE for this login only when
installed by protected migration custody.
The existing application NOLOGIN schema owner owns it. PUBLIC, runtime and other
service identities receive no execution grant or direct application-table DML.
Retain FORCE RLS, fully qualified objects, fixed `pg_catalog,pg_temp` search path
and exact owner/function/ACL catalog checks. The concrete backend passes only the
bounded request, path and actual peer provenance. SQL independently resolves
current enrollment, command, binding, publication and original authority; no
arbitrary SQL, role, callback or precomputed authorization Boolean is accepted.
Use the existing Python resolver as a semantic oracle for expired, denied and
unavailable outcomes, with SQL parity tests.

Use the published Case222 composed lock order and READ COMMITTED, with
2/5/10/5-second lock/statement/transaction/idle bounds. Recheck current denial and
database time after waits and before commit. Perform no external work under locks.
Commit the exact receipt, transition, projection and Event tuple with its row
counts and deferred consistency. Current worker and C10 authority precede replay;
final retries preserve original human decisions and never renew them. A lost
acknowledgment permits only exact replay, never a second transition.

Return the saved sanitized `CommandReceipt` with status 200, `Cache-Control:
no-store` and server correlation. A valid worker's committed rejected or expired
business receipt also returns 200. Use existing Problem semantics: 400 malformed,
422 schema, 413 size, 401 missing/expired peer, 403 purpose/revocation, 404 invisible
ownership, 409 digest/stale association, 503 unavailable current C10/dependencies
and sanitized 500 unexpected failure. Unavailable authority writes no final receipt.

## Concrete initial application owner

The private `InitialCaseApplication.commit` interface accepts only the actual
listener ASGI `scope`, path `case_id` and bounded `request_bytes`, and returns the
saved canonical receipt bytes. Only this concrete owner calls
`aep.commit_initial_create(case_id text, request_bytes bytea,
peer_certificate_sha256 text, peer_not_before timestamptz,
peer_not_after timestamptz) RETURNS bytea`. Peer arguments come from
`transport.peer_from_scope`; caller headers and supplied authority records refuse.

The function requires the exact initial-writer session user and protected
application database/deployment/environment correspondence. Discover scope from
the immutable enrollment joined to the globally unique peer fingerprint, then
set scoped transaction values internally. Incoming GUCs supply no authority.
Revalidate complete enrollment/evidence joins, validity and revocation with the
unchanged `INITIAL_CREATE` purpose. Reuse the current-reader validation semantics
inside the fixed closure; its existing runtime-only identity check must not be
replaced with an arbitrary role parameter.

Bound discovery before taking the published composed locks, including locks
taken by triggers. If rereading discovery requires an earlier lock, abort and
restart. Require the original sequence-one command, generation-one binding,
null Run, exact Case/input association and recomputed canonical decision digest.
Join both the actual active configuration and current Case registration
head/observation: deployment, environment, tenant, project, recovery, release,
registry, policy, namespace, Worker Deployment/build and enrollment must agree.
Global configuration alone cannot replace the Case-specific current publisher.
Current worker and binding authority must pass before reading a terminal result.

**Cancellation is a writer-admission refusal:** return 403 without changing any
tuple, before original-human classification or terminal replay. Preserve the
existing cancellation write guard. Drainage and sealing remain their own owner;
this writer cannot bypass them to create even a negative application outcome.

For pending processing, resolve the retained initiating session through current
provider, principal and project grants. Require current `chat.use` and original
source/audience narrowing; a later login cannot replace the original session.
Expiry yields the expired receipt, affirmative denial yields rejected, and
unavailable or ambiguous authority leaves the received tuple unchanged. Source
grants must have actual current originals. Recheck denial and database time after
waits and immediately before commit under the stated transaction bounds.

Reuse the existing journal; create no second receipt or application ledger:

- Applied: finalize the original receipt, insert transition one, create projection
  and Event one, and advance processed-command/transition cursors to one.
- Rejected or expired: finalize receipt and transition one, advance processing
  cursors, and keep projection/Event counts zero.
- Unavailable: retain the received receipt and every watermark unchanged.

Preserve already admitted later commands and `workflow_bindings.next_sequence`.
Check exact affected rows and deferred tuple consistency. Render fixed-schema
canonical bytes against the Python `canonical_json` oracle, never `jsonb::text`.
The Event is server-owned `case_created`, summary `Case created.`, empty resource
references and original command/binding causation; its timestamp equals the
projection timestamp. Replay compares the retained decision digest and returns
the saved receipt/transition bytes without renewing human authority or Events.
Send success only after commit acknowledgment; lost acknowledgment stays unknown
until exact authenticated replay resolves it.

Implement the fixed SQL authority and atomic writer as one bounded pack, with an
unnumbered catalog contribution; root integrates numeric migrations serially.
Test actual initial-writer execution and PUBLIC/runtime/Jira-login/direct-DML
refusal, forged GUCs, wrong purpose/scope/build/recovery, current denial after waits,
both arrival orders for publication/cancellation, duplicate concurrent commit,
digest conflict, late rollback, malformed stored bytes and exact outcome tuples.
A separate transport pack owns mandatory-mTLS and transaction custody, including
disconnect, timeout and lost acknowledgment. Its database operation must be joined;
disconnect cannot create an unowned commit attempt.

Fixture-written C10/application prerequisites prove SQL mechanics only. Genuine
positive Case acceptance still needs the positive Case registration publisher,
qualified CaseWorkflow/Activity polling and ordinary worker delivery. Source-bound
cases additionally require a genuine source-grant publisher. Neither pack grants
Jira preparation, execution or runtime qualification.

## Case-only service policy

Add `service_policy` only to `ActionTemplate.approval_requirement`. The enum grants
no authority itself. Its first consumer is the exact Case-owned
`case_jira / jira_create` operation from a genuine applied generation-1,
transition-1 original. Task/Run paths and human `ActionProposal`/`ActionView`
contracts must refuse this mode. Detached eligibility is never current authority.

Resolve one current `PolicyProfile` from genuine C10 `policy_id` and
`policy_digest`, and one exact reviewed Jira-create template from the current
registry closure. Its ID must appear in `allowed_action_template_ids`.
For this decision, `human_gated_action_ids` and `prohibited_action_ids` contain
template IDs. Prohibition wins; human gating also refuses the automatic path.
Require exact `service_policy`; never convert `task_scope`, `human_gated` or
`prohibited` to consent. Original Case creation approves no human-gated effect.

Resolve one current Jira `ServiceBinding`, its `IntegrationProfile.binding_id`
and qualified create/readback tool mapping; ambiguity refuses. Require MCP
transport, exact server/protocol/schema identities, `ToolDefinition.kind=mcp`,
create-tool `effect_class=effect`, matching `authorization_policy_id` and exact
`action_template_id`. Template executor, tool execution route and integration
writer route must match. The authentication profile must allow the destination
binding and exact MCP target. Preserve current connection, identity, scope,
capability, residency and qualification generations.

The genuine qualification owner supplies the exact static project/type, required
fields, create schema, atomic correlation capability and authoritative readback
mapping. A tool name or structurally valid registry is insufficient. Require
template `effect_class=mutation`, `remote_idempotency=reconcile_only`, null
compensation template, qualified readback adapter and duration at most 20 seconds;
all narrower Case219 bounds still apply.

Resolve current principal/project/tenant, source and audience denials independently
of the expired browser session. Do not manufacture `SessionView` or use the pending
creation session resolver. Recheck current purpose-specific enrollment, publication,
recovery, cancellation and effect fences before preparation and replay. Replay
cannot refresh policy, payload, destination or qualification; current denial
refuses and changed retained semantic binding conflicts instead of retargeting.

## Consumers and verification

Preserve the exact `task_scope` requirement in public-web admission and its design
predicate; add explicit `service_policy` negative cases. Task-permission checks
must cover the new ActionTemplate value, its exclusion from human proposals/views,
Case-only eligibility and Task/Run refusal. MCP reference validation remains
structural linkage, and email proposal binding remains identifier association.
Unimplemented effect paths stay unavailable; no non-human default grants access.

Update the three current schema mirrors, active domain/design-closure/public-web
fixtures and current-configuration fixtures. Regenerate frontend API, runtime
schema and identity through the existing generator; verify its permission output
too. Preserve historical OIDC schemas, slice008 fixtures, extraction snapshots and
the previous API snapshot. Qualification requires meaningful negative, replay,
current-denial and actual SQL controls, not only structurally valid fixtures.

The current provisioning pack creates four inert logins and proves distinctness,
missing-field refusal, password preservation, unsafe-role refusal, headroom and
application-only access without new object privileges. A separate policy pack
returns detached eligibility. The later writer requires actual TLS provenance,
fixed SQL authority and both-arrival-order publication/revocation/cancellation
tests. Numeric migrations and catalog integration remain serialized. Genuine C10,
issuer/custody, worker execution, Temporal delivery, initial application and Jira
qualification remain separate prerequisites and unfinished delivery.

## Private transport and lifecycle source evidence

The private mandatory-mTLS initial-Case listener is integrated. It derives peer
identity from the actual connection, enforces the bounded five-field request and
uses a dedicated authenticated initial-writer pool. READ COMMITTED and the
2/5/10/5-second timeouts precede the fixed SQL call. HTTP 200 follows COMMIT
acknowledgment; an unknown acknowledgment permits only exact authenticated replay.
Startup success and failure cleanup, request return and shutdown retain the one
actual cleanup task, shield and join it through cancellation, then propagate
cancellation after connection custody settles. They do not detach a commit,
retry the operation or substitute another connection.

The listener uses its single pinned h11 framing parser. Equal Content-Length
fields normalized by that parser have one interpretation; conflicting lengths,
transfer encoding, forwarded peer identity and duplicate application-controlled
headers refuse. Encoded path/query ambiguity remains rejected. The original
strict-all-duplicate-fields trial remains failed; the separately declared framing
qualification uses this parser boundary, without changing the shared transport.

Independent rereview found zero remaining scoped findings. Four original
startup/shutdown cancellation failures are retained. Final qualification passed
63 native TLS/SQL and 77 affected cases; all four lifecycle controls recorded
one lease and no fixture recovery. Four fixture resource sets are absent and
90 listener lifecycles joined. Earlier trials with a defective cleanup oracle
remain separate and confer no final cleanup proof. These are fixture mechanics:
ordinary migration, genuine Case publishers and polling, signed installation,
installed deployment and runtime qualification remain separate.

## Selected composed lock-order correction

Use one composed order across initial application, message application and
current-source participants. Omit ranks that an operation does not use, but do
not acquire an earlier rank after a later one:

1. Foundation/schema advisory, before protected relation access when used.
2. Lifecycle operator command-id advisory, where applicable.
3. Sorted tenant guards.
4. Original session, identity provider, principal and project authority, with
   existing command/operation serialization where required.
5. Lifecycle advisory for the exact deployment and environment.
6. Current-source enrollment guard and the fixed source-table locks, when used.
7. Platform advisory and the existing fixed platform/publication/registration
   row order.
8. Case fence, then workflow binding.
9. Receipt/application head and exact transition, message, projection and Event
   writes.

Discovery is bounded and non-authorizing. Revalidate discovered identities after
locks; a changed identity requiring an earlier lock aborts rather than acquiring
backwards. No external work runs under these SQL locks. Current peer, human,
source, cancellation and original deadline checks remain mandatory.

The three-path initial-writer correction moves foundation acquisition ahead
of protected relation discovery and lifecycle acquisition ahead of platform. It
preserves tenant/session/project before lifecycle and all existing identities,
privileges, signatures, request bytes and outcome rules. The initial application
SQL is an unnumbered contribution outside all M1–M70 source closures; historical
migration owners remain unchanged. Qualify the replacement database body
explicitly rather than treating a Python edit as an installed SQL replacement.

Use actual two-connection barriers for foundation waiting before protected reads,
lifecycle revocation and expiry, tenant/session revocation, cancellation/admission
and source lifecycle/platform contention. Preserve exact replay, lost reply and
expiry behavior, and independently verify all 70 historical checksums.
The correction passes 114 focused cases (eight unit and 106 native), with zero
independent review findings and unchanged historical checksums. Root composition
passes all eight unit cases. Qualification uses explicit fixture body replacement;
it does not establish an existing-database upgrade or genuine controller authority.

The migration original owner's Q continuation and the Case service-login
transaction remain distinct authority owners. Q must acquire its fixed human
authority phase before lifecycle on the original owned connection. A migration
session cannot call the Case service-only commit, and a Case connection cannot
manufacture enrollment-owner custody. Their separately authenticated continuation
interfaces and current installation originals remain prerequisites.

## Selected message application writer

Implement a separate unnumbered SQL contribution for `commit_case_message`.
The selected workload tuple is `asa-case-worker / asa-case-application /
commit_case_message`, with custody purpose `private-commit-case-message`.
Use the existing `case_command_control` service login and its bounded shared
pool. Do not reuse the initial-writer identity, add a fifth login, expose SQL
credentials to the worker or enlarge the 256-KiB per-purpose and 768-KiB shared
custody limits. This selection does not install a message-purpose enrollment.

The fixed entrypoint is `aep.commit_case_message(case_id text, request_bytes
bytea, peer_certificate_sha256 text, peer_not_before timestamptz,
peer_not_after timestamptz) RETURNS bytea`. Its future private route is
`POST /internal/v1/cases/{id}/messages/commit`. Only the actual mandatory-mTLS
listener supplies peer provenance; forwarded headers and caller-provided
authority refuse. The closed request is at most 4 KiB and contains exactly
`schema_version: 1`, `command_id`, `workflow_binding_id`,
`transition_sequence` from 2 through the safe-integer maximum, and
`decision_digest`. Committed negative business receipts also return HTTP 200.
The SQL contribution does not mount the route or create a listener/pool.

Only protected application migration custody installs the fixed SECURITY
DEFINER closure. Grant only the selected service login EXECUTE; helpers stay
private. Preserve FORCE RLS, exact catalog/body/owner/ACL checks, fixed fully
qualified objects and READ COMMITTED. The actual transport must establish
2/5/10/5-second lock/statement/transaction/idle bounds before invocation.
Use the composed lock order above, including foundation before protected reads
and human authority before lifecycle. Discovery grants no authority; changed
identities that would require an earlier lock abort the transaction.

Authenticate the exact message enrollment, actual peer lifetime/revocation,
deployment/environment and complete current configuration/C10/build/recovery
joins before replay or mutation. Derive scope from genuine retained enrollment;
incoming GUCs and the initial-create purpose confer no message authority.
Join the exact follow-up command/input to the initial intake, generation-one
Case and binding. Require message kind, null Run, original input digest and
objective; the application head keeps its initial command association.
Recompute the published decision preimage, including expected objective
revision, without caller outcome, timestamps or generated identifiers.

For pending processing, match `resolve_pending_message_authority`: the original
contributor session, both `chat.use` and `case.contribute`, current project and
content permission, initial and follow-up sources, Case access and current
audience membership. START expiry is not a message deadline. Recheck original
and current session expiry, idle expiry, command/generation deadlines and source
authority after waits and immediately before commit. Cancellation refuses
before replay or human classification, without writing a negative outcome.

After current workload authentication, use this outcome precedence:

| Condition | Outcome |
| --- | --- |
| Message authority unavailable or ambiguous | Leave received; no transition. |
| Message authority expired | Existing expired outcome and reason. |
| Message authority explicitly denied | Existing rejected outcome and reason. |
| Valid message authority; initial create rejected | Rejected, `initial_create_rejected`. |
| Valid message authority; initial create expired | Expired, `initial_create_expired`. |
| Initialization unresolved | No transition; retain original state. |
| Valid authority and applied initialization | Apply the contiguous message transition. |

Never skip a received or ambiguous predecessor. An applied message atomically
finalizes its existing receipt, appends the exact immutable message, transition,
projection and `conversation_changed` Event, and advances the independent
cursors with expected-head CAS. Negative outcomes append no message, projection
or Event. Exact committed replay authenticates current workload/binding custody
and returns the saved receipt and identifiers; it does not reconsider expired
historical human authority or compare an old receipt with the latest projection.
The transport acknowledges only confirmed commit; lost replies remain unknown
until exact authenticated replay.

The selected source packet contains new message records, SQL, authority SQL and
catalog verifier plus focused unit/native tests. Preserve M33 and the initial
writer unchanged. Required controls cover purpose/scope/role/helper refusal,
both permission removals, contributor substitution, audience/source changes,
post-wait expiry, START-expired/message-valid success, ordered
applied-negative-applied processing, concurrent CAS, cancellation, rollback and
lost-reply replay. Fixture-owned tuples establish storage mechanics only.
Actual message enrollment, current originals, numbered installation, transport,
Temporal execution and complete Case delivery remain separate prerequisites.

## Selected message-purpose delivery

The current credential and registrar owners will admit the distinct message
purpose while preserving every initial-create record and digest. Message
credential requests and responses bind `credential_purpose: commit_case_message`
into the existing request digest. Other preparation purposes gain no enrollment
admission. Initial-current-worker reads remain initial-create-only.

An independent, unnumbered SQL contribution replaces only the closed enrollment
and evidence constraints for these two variants. It authenticates exact fixed
predecessor definitions and preserves retained rows, joins, deferred consistency,
ACLs and role boundaries. It never edits historical migration modules or learns
expected catalog definitions from the database under inspection. Complete source
closure excludes mutable current registrars and controllers. Ordinary numbering
and authenticated installation are separate acceptance boundaries.

One `CaseCommandControl` owns the existing declared command-control pool from
protected startup files. The message application shares this owner and the
existing mandatory-mTLS private listener, with only the fixed message commit
route. Actual transport scope supplies peer identity. Preserve request limits,
SQL deadlines, same-connection commit, cancellation joins and unknown-commit
recovery through exact replay. Do not substitute initial-writer or migration
credentials or create another full-size pool.

Source and fixture mechanics do not establish actual enrollment, startup-file
delivery, installed originals or a new worker client. The detailed selected
contracts and proof requirements remain in [FEAT-037](../design.md#feat-037-workflows-and-effects).

The reviewed seven-file transport composition is now integrated. Its destination
checks pass 42 unit tests and 34 actual local mandatory-mTLS/service-login/SQL
controls, including replay, closed input and purpose refusal, pool exhaustion,
same-connection commit, lost acknowledgement and joined cancellation. Independent
verification confirms 68 resource-absence checks and 220 imported source origins.
All earlier failed trials remain retained. These fixtures establish current-source
mechanics; they do not establish genuine enrollment, ordinary installed startup,
cluster delivery, a message client or a Temporal Activity.

## Loader credential preparation and selected service

The integrated closed loader credential contribution passes 251 unit and 51 local
native controls, with 34 independent cleanup observations. It preserves initial
and message bytes, authenticates the fixed complete predecessor catalog and
changes only two CHECK constraints. Ordinary numbering, signed installation and
genuine cluster custody remain separate qualification work.

The [selected authenticated command loader](../design.md#selected-authenticated-command-loader)
uses the existing CaseCommandControl pool and actual loader TLS peer. Its fixed
private route returns a bounded contiguous prefix of command references after
current registration/configuration/recovery joins. It changes no business state,
preserves expired references for ordered commit-owner resolution, refuses cursor
gaps and never converts errors into an empty successful batch. The loader
service, SDK and Temporal source components are integrated. The built-Go
transport trial did not reach SQL; ordinary startup, polling, genuine enrollment
and complete workflow qualification remain unverified.
