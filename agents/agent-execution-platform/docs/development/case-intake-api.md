# Case intake API

The initial ticket API persists a Case, its initial user message and one durable
received command. It creates no Run, agent, execution reservation, provider call,
source-content fetch or notification. Start delivery and deterministic workflow
application remain separate owners.

`POST /v1/cases` accepts the existing closed `CaseCreate`: `message`, explicit
`application_project_id`, and optional `source_binding_id`. It requires current
`chat.use`, a content-eligible project/session, Origin/CSRF and contract identity.
The single Idempotency-Key is 16–128 ASCII letters, digits, underscores or hyphens.
The 202 response is the original `CommandReceipt`, with a Location and bounded
retry lifetime. Keys are scoped to tenant, actor, operation and project; a changed
body conflicts, and retry never extends workflow, human or source deadlines.

One transaction writes Case/message, generation-one fence, binding, canonical
input bytes, command, received receipt and unique pending start handoff. Existing
approval command constraints remain in the explicit approval branch. Case input
uses `input_kind=case_create` with null approval fields and a byte-bound payload
digest. Migration 27 owns these additions; it changes neither migrations 25/26
nor local-operator audit policy.

New tickets also require a notification original in the same transaction.
Its schema contribution is still unnumbered. If that insert encounters an
absent table, the API returns 503 `dependency_unavailable` and rolls back
the entire intake. It exposes no receipt location or retry expiry. The
[upgrade checks](../../tests/integration/backend/test_case_upgrade.py)
inspect both ordinary migration 66 and 71 with the same prior project and
verify that repeated requests leave no ticket, command, handoff or retry row.
They do not establish successful intake on either schema.

`GET /v1/commands/{id}` dispatches stored `create`, `message` and `approval` kinds to their
respective original-authority owners. Case receipts and exact retries require the
original actor's current `chat.use` and content/source/audience rights plus the
original policy narrowing. They do not require requalification of new intake.
`GET /v1/cases/{id}` independently requires current `case.read`, source/content
rights, and either the original creator or current membership in the stored
project-group output audience. The creator bypasses membership only. Project-wide
`case.read` alone does not expose unrelated Cases. Authenticated opaque event
cursors bind the actual reader, Case, project, committed projection and authority;
this increment does not implement event streaming.

The later [detail-reader extension](case-projection-reads.md) consumes committed
M30/M33 application projections. It retains projection zero for absent progress
or negative initialization, uses the latest committed projection for applied
history, and never advances from a pending or rejected message alone. Current
access checks and command admission retain their existing owners.

## Slack direct-message selection

For an authenticated new direct message, the private
[selection component](../../src/ai_support/cases/slack_selection.py) expects
the protected inbox identity and digest, original issue time and current
channel link. It reads the tenant's identity lease and samples the database
clock after waiting. The link must have been verified by issuance and must
still be active. A five-minute window excludes its exact end. The handle
contains 32 random bytes and conveys no authority by itself.

An authorized read projects only the handle, revision, state, selected
project and expiry. The pending view leaves the project empty regardless
of browser state. A choice requires an explicit project and integer revision.
Resolve current content access for that exact project. The component checks
`chat.use`, visibility and the linked user. It builds a proposed successor
without writing. After an exact idempotency lookup, replay must reauthorize
and reproduce the entire committed successor before returning its view.

The [local identity test](../../tests/integration/backend/test_slack_selection_identity.py)
uses two signed browser logins and a real SQL lease across migrations 66
and 71. The event and channel link are synthetic. The test creates no ticket.
The [channel contract](../contracts/behavior/channels-and-public-api.md#slack-dm-project-selection)
still requires signed input, durable inbox and link ownership, session and CSRF
checks, source policy and an atomic write covering selection, normalized
admission and outbox. These checks enable no HTTP endpoint or Slack delivery.

## Ordinary message admission

`POST /v1/cases/{id}/messages` accepts the closed `CaseMessage`: `message`,
`generation` and `expected_objective_revision`. It requires current `chat.use`
and `case.contribute`, content-eligible access, and the same own/shared Case and
original source/output-audience narrowing. It adds no `case.read` or `task.start`
operation requirement. The existing Origin, CSRF, contract identity and exact
Idempotency-Key rules apply. An authorized exact retry returns its original 202
receipt before new admission fences; a changed intent conflicts. Message receipt
reads require the original contributor's current permissions and Case access.
Both revision fields require exact positive safe integers before retry lookup;
an integral float cannot reuse an integer request's canonical digest.

New admission locks the Case fence before its registered workflow binding and
checks the current C10 observation, registration, policy, release/build and
recovery against that stored binding. A stale objective, stale generation or
sealed generation returns 409 without mutation. Initialization may still be
received, rejected or expired: a negative initialization alone does not seal the
generation. This received-only subset does not publish the full product's durable
post-seal outcomes or authorize reopening, and does not qualify the complete
message lifecycle or C13 behavior.

One transaction appends the immutable 13-field `case_message` input with the new
contributor's six-field original-session reference, the next `message` command,
its received receipt, and a pending `signal` handoff, then advances the existing
binding sequence. It creates no message business row, Case projection, Event,
Run, agent or start intent. Current generation-one bindings retain null Run
correlation. Signal delivery and message application remain unimplemented here.
The create-only pending authority resolver is not a message application grant.

The message deadline is bounded by the stored generation, new initiating session
and current narrowed source expiry. It does not reuse the initial start deadline.
Normal admission counts every unresolved command on the binding, including the
initial command and control entries, plus the proposed command's complete
canonical input bytes. Reserved control ceilings are unavailable to this route.
Only a valid, matching applied/rejected/expired receipt releases capacity;
missing or ambiguous receipts remain pending. Missing or malformed inputs,
digest mismatches and invalid required Case canonical bytes refuse admission.
Approval inputs retain their existing optional canonical-byte column: their
complete stored record is canonicalized and counted. Final authority, source,
deadline and capacity checks run after writes and before transaction completion.

Forward migration 32 adds only the explicit message input branch and its scoped
association guard. Historical migrations, approval/create constraints, immutable
input rules, runtime privileges and the existing journal owner remain intact.
All 237 component cases and ten declared actual HTTPS/API/PostgreSQL message
criteria pass. The native trial covers received admission, exact retries,
concurrency, authority, capacity and rollback with fixture-owned C10/source
prerequisites. Saved custody observations show only the declared login reads;
Case and session operations introduce no credential reads. Source/runtime
postflight and independent cleanup pass. Listener observations cover 17 sampled
ports, supplemented by exact resource-owner and process/group absence checks.
The earlier one-pass/teardown-error trial remains failed; its successor changes
only the first criterion's fixture guard. Separate historical migration fixture
updates are outside this native capture. No worker, Temporal delivery, applied
message, or post-seal qualification is claimed.

## Protected declarations and prior authority

`Settings.case_intake` is optional. When present it requires a validated
`deployment_profile` and an explicit protected `environment_id`; the API's release
identity is not deployment scope. Malformed or partial inputs fail startup.
No declaration or `qualified_for_runtime=False` configuration assembly grants
intake authority.

The API only reads current C10 registration observations/heads and current
application source bindings, audience snapshots and source grant projections.
They retain canonical bytes/digests and scoped provenance. The database denies
runtime publication, replacement and revocation of these records. The qualified
predecessor publishers are not implemented by this increment.

The C10 head is protected by the existing tenant guard: Case readers hold its
shared lock, while authority-writer triggers take its exclusive lock. Runtime
keeps SELECT-only access to the authority tables. The head is the live recovery
fence. It must match immutable
verification/activation recovery and the protected Domain/session pin. Recovery
must clear or advance affected heads before intake resumes. Missing or revoked
heads disable new intake without becoming a blanket prohibition on authorized
history.

The initial audience is an exact project-owned access group with a complete
1–100-recipient projection. This does not limit ordinary group administration.
The identity owner materializes complete membership and current `case.read`
eligibility; the Case request checks current group and tenant epochs instead of
performing external checks under locks. New members invalidate old audience proof.
Source intake needs independent sender and complete audience source grants.
Freshness is bounded by their original ACL observations, the selected SourceProfile
and PolicyProfile; materialization cannot renew an old ACL observation. Known
authority changes invalidate grants through the tenant fence. Routine refresh of
unchanged authority does not recursively advance that fence.

The source publisher verifies active connection/resolver/issuer authority. Current
reserved connection metadata cannot substitute for that qualification. C13 only
persists exact ExternalEvidenceReference metadata and the user-authored message.
Later content fetch, materialization and delivery need their existing owners'
fresh, request-bound non-reusable authorization decisions.

## Pending initialization authority

`resolve_pending_case_authority` composes the existing private
`CurrentProjectAuthority` resolver with current registration, source and audience
reads. It uses the immutable command's original six-field human reference and
canonical input digest. The returned frozen `PendingCaseAuthority` contains
current observations; it is neither worker authentication nor a reusable grant.
The original registration, policy, source identity and output audience cannot be
replaced by a newer default. Current projections may refresh the same authority
without extending the stored command or original human deadline.

The internal `CurrentAuthorityError` keeps three outcomes separate:

| Outcome | Meaning |
| --- | --- |
| `expired` | Fresh database time reached the original human, current session or stored command deadline. |
| `denied` | The shared session/project resolver reports a known current denial, or an exactly scoped, validated source binding or grant explicitly records revocation. |
| `unavailable` | Evidence is missing, malformed, stale or ambiguous, including null registration heads, projection epoch mismatches and expired source freshness. |

Generic HTTP 401/404/503, database errors and validation exceptions never imply
known revocation. The resolver checks time again after its reads, including
before returning a terminal revocation outcome. It performs no application
mutation. Ordinary HTTP receipt/replay handling keeps its existing translation
and uses the requesting session's current rights; it does not adopt this pending
command's original session requirement.

The future Activity still needs independently authenticated worker and exact
stored command/binding/build context, the established tenant-before-session and
Case-before-binding lock order, and fresh authority and command/start/generation
deadline checks immediately before commit. This reader implements no Activity,
C10 publisher, receipt transition, Temporal dispatch or execution authority.

## Verification boundary

Focused unit tests cover declaration/record joins, canonical identity, source and
audience independence, deadlines, recovery, original history and current rights.
The native tests use the existing owned HTTPS/PostgreSQL fixture and actual
product HTTP requests. Fixture setup explicitly installs prior C10/source
authority records and configures the owned API before any Case action; it never
precreates a Case, command, binding, receipt or handoff. Those tests establish
consumption and fencing of predecessor records, not their real publication,
credential activation, upstream ACL refresh, Temporal start or agent execution.
Native execution requires its separately declared resource owner and evidence;
test source alone is not a passing native result.

Pending-authority unit controls exercise the real resolver and Case producer
against a SQL-boundary fixture, including explicit versus ambiguous denial,
original identity narrowing, later clock boundaries and unchanged HTTP errors.
They are synthetic component evidence, not native locking or worker qualification.

The original-session authority foundation now has 82 distinct passing native
criteria across six declared trials, including login/session rotation, revocation,
locking, retained history and ledger replay. The first Case trial failed on a
fixture-created partial session; the reviewed successor used the existing actual
session. Product bytes were unchanged across those trials, all independent
cleanup checks pass, and the failed trial remains retained. This is combined
coverage, not one complete 82-case run. It predates the pending-authority resolver
below and does not qualify a C-10 publisher, worker or workflow application.

The later pending-command resolver composes the original human session, current
registration and source/audience owners without writing application state.
Exact validated current revocation is denied; original human/session/command
expiry is expired; missing, malformed, stale or ambiguous evidence is unavailable.
It rechecks database time after reads and before returning a terminal denial.
All 202 focused tests pass, including 58 new controls and 144 existing regressions;
independent review, lint, formatting and scoped types pass. Combined backend
type checking passes 159 files. This is synthetic component evidence; native
locking, authenticated worker identity and final commit authority remain separate.
