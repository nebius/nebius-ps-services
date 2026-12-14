# Durable agent drafts

Authorized project authors can save and revise agent settings through the API
and WebUI.
Readers can list and retrieve the current revision. These operations save
configuration only; they do not activate an agent or create workspaces, Runs,
tool sessions, model requests or schedules. The WebUI lists saved drafts and
edits their purpose through Purpose → Capabilities → Review while preserving
their other settings. Profile selection alone remains read-only. Configuration checks retain explicit
draft blockers. Activation admission rejects unavailable authority; successful
activation remains pending.

Both editors show the current step in an ordered indicator and a heading with
its position. Forward and back transitions focus that heading; Tab continues
into the step controls. Entered values remain available when going back. Initial
mount, same-step updates and rejected validation do not take focus. This behavior
does not save, validate, activate or start an agent by itself.

## Routes and authority

All routes use `/v1/tenants/{tenant_id}/projects/{application_project_id}`:

| Method and suffix | Input | Result |
| --- | --- | --- |
| `POST /agents` | `AgentDefinitionCreate` | `201 AgentDefinition` |
| `GET /agents` | Optional `limit` and `cursor` | `AgentDefinitionPage` |
| `GET /agents/{id}` | No query parameters | `AgentDefinition` |
| `POST /agents/{id}/revisions` | `AgentDefinitionRevision` | `200 AgentDefinition` |
| `POST /agents/{id}/validate` | `AgentDefinitionCommand` | `200 AgentDefinition` |
| `POST /agents/{id}/activate` | `AgentDefinitionCommand` | `409` while current activation authority is unavailable |
| `POST /agents/{id}/disable` | `AgentDefinitionCommand` | `200 AgentDefinition` with disabled head |

Reads require current `project.agents.read`; writes require current
`project.agents.manage`, Origin/CSRF checks, the session contract identity and an
`Idempotency-Key`. Tenant/project administration alone does not grant content
access. Suspended projects and revoked author permissions are checked before
receipt replay. Unknown or foreign objects are not disclosed.

Creation accepts canonical `AgentSettings`. Revision also requires the exact
`expected_revision`; concurrent conflicting revisions return `409`. Exact retries
return the admitted result, including an earlier revision after a later edit.
Reusing a key with different input returns `409`. Preserve the same request and
key only within the server's published retry lifetime.

`expected_revision` and a selected profile's `revision` must be exact positive
JSON integers no greater than `9007199254740991`. Integral floating-point values
such as `1.0` are rejected with `422`, even when their canonical JSON digest
matches an earlier integer command. Current write authority is checked before
these semantic checks, and these checks precede historical receipt lookup.
The locked current head cannot advance past the same safe-integer ceiling;
that conflict returns `409` without a new revision or receipt. Exact integer
replay retains its original response and does not move the current head.

Name and instructions must contain non-whitespace text. A selected profile must
match the release catalog's identifier, revision and digest, plus its template
and output contract. Unsupported NUL text is rejected before persistence.
Agent path identifiers reject NUL and values longer than 512 characters before
storage access or retry admission.
Unresolved model, resource, budget and tool references may be stored as draft
intent; they grant no capability and are not silently replaced with defaults.
Every new revision reports `draft` and `configuration_not_checked`.

## Disable and requested safeguards

Disable binds the exact saved revision and candidate digest. It clears the active
revision, sets `disabled` with `agent_disabled`, and preserves immutable settings
and history. Current authority is checked after receipt and head-lock waits and
before transaction completion. Head changes and retry receipts commit together;
replaying an older disable receipt cannot disable a newer draft.

The saved editor exposes independent requests for public web, workspace files,
code execution, external effects, project memory and background eligibility.
Turning code off also clears its network/destination requests. Other selections
remain intact. These requests grant no access and start no work. New-agent
creation retains its narrower Conversation-only contract.

Unsaved edits and unresolved configuration checks block Disable. An uncertain
disable retains its original body/key for an eligible retry. Reading the current
disabled state can reconcile the editor, but does not attribute a receipt to the
earlier request. Access changes discard stale responses and protected editor data.

## Blocked activation admission

The existing activation operation checks current content access and
`project.agents.manage`, the exact integer revision and candidate digest, and the
canonical transport retry key. It uses the existing scoped receipt lock and
locks the current saved head. It then reads the matching immutable revision in
a separate statement, including a successor committed while the command waited.
Current authority is checked again after each lock wait and after the bounded
configuration check.

The initial implementation returns `409` when current activation authority is
unavailable. It does not save new diagnostics, create an activation receipt,
append a revision or move the active head. Existing validation receipts, settings
and any active predecessor remain unchanged. A repeated rejected request is
checked again; it is not a replay of a committed activation. Saved `validated`
state or empty blocker lists do not establish current model, installation or
capability authority. No positive activation producer is implemented.

Unknown or inaccessible agents return `404`; current permission loss or project
suspension returns `403`, and session expiry returns `401`, including after
waits. Invalid command fields and retry keys remain rejected before receipt
lookup. A stale exact revision or digest returns `409` without effects.

The focused unit checks use an inert SQL substitute. New HTTP/PostgreSQL criteria
cover repeat and concurrent refusals, exact request/scope checks, changed
authority and expiry at receipt/head waits. Their synthetic `validated` head and
active predecessor are declared setup for refusal and preservation, not
successful activation proof. They compare existing application-table state and
custody observations across each rejection window. Native execution is a
separate gate; these criteria do not qualify future execution owners.

Expiry-wait fixtures shorten the absolute session lease and idle deadline together
before the request. The idle deadline stays within that lease so admission can
reach the held lock. The tests observe the wait, let the original short lease
expire, then require `401` and unchanged command/draft state. Activation trials
also retain complete application-table and custody comparisons, accounting only
for the two declared fixture deadline updates before the request.

Successful eligible activation, durable successful activation replay and the
complete Create agent composition remain separate work. This endpoint creates
no workspace, Run, model call, tool execution or schedule.

## Storage and pagination

Application migration 6 adds immutable `agent_definitions` revisions and a
current `agent_definition_heads` row. Runtime credentials cannot update or
delete revision rows. Both tables enforce tenant and project row-level security.
Settings, current head and retry receipt commit atomically; a failed write leaves
none of those partial effects. Revising a definition preserves its previous
active revision without mutating that revision's settings.

List requests accept 1–100 items (default 50) and return an opaque continuation
bound to current scope and authority. A page may contain fewer items to remain
under 1 MiB. Continue until `next_cursor` is null. The database cursor fetches
one document at a time, with at most one document of lookahead beyond the page.
Responses use the existing `no-store` and request-ID boundary.

Bounded asynchronous body admission precedes the complete synchronous transaction
in the existing thread pool. Connections stay wholly within that worker. Actual
HTTPS lock-wait tests verify independent session responsiveness while a draft
writer is blocked, followed by the product's revision commit after fixture lock
release. The agent and model draft suites pass 28 cases together.

## New-draft WebUI

Choose a release profile or Custom in an explicitly selected AEP project, then
enter a name and instructions. The editor preserves the exact selected profile
reference, template and output contract; Custom starts a blank General agent.
Creation currently supports conversation-only drafts. Model, scorer, tools,
helpers, references and extensions remain unconfigured, and saving starts no
work. Authorized project readers can see the saved definition.

The capability step uses current scoped
[authoring options](agent-authoring-options.md). Resource and budget references
and each safeguard request must be explicit. Declared budget ceilings are shown
separately; the editor neither invents defaults nor clamps user requests to those
ceilings. Missing options prevent this editor from saving, without changing the
API's ability to store an incomplete draft.

Creation validates the returned scope, settings, candidate digest, first revision,
draft state, null active revision, configuration blocker and Location. Refresh
saved drafts to open the definition. An uncertain create leaves an opaque outcome
marker in the shared session creation registry across navigation and access
refresh. The exact input and key remain editor-local; explicit retry is possible
only while the editor retains them and the existing timing rules allow it. A
later denial does not prove the original request had no effect. Full reload ends
the in-memory guard.

## Saved-draft WebUI

Within an explicitly selected AEP project, current readers can open saved drafts;
current authors can revise the name, description, instructions and examples.
Resource/budget references and requested model-call, cost and duration limits
can also be revised; other capabilities remain exactly as saved. Save sends the selected
revision as `expected_revision`. The client validates the returned identity,
scope, revision and settings before displaying success, and rejects an older
projection. Scope changes, access refresh and sign-out clear protected content.

An uncertain save retains the exact request and idempotency key. Explicit retry
requires valid server time and expiry headers, with a conservative allowance
measured from request start using both wall and monotonic clocks. Page lifecycle
changes revoke retry permission, including for a response still in flight.
Missing or expired timing and conflicts require checking the latest revision.
There is no automatic replay or replacement key for an uncertain save. Definitive
validation rejection leaves the input editable.

The saved-draft capability extension changes resource/budget references and
three requested usage limits while preserving other settings and exact retries.
Replacement profiles must come from validated current scoped choices. Unchanged
unresolved references remain valid inert draft input, including purpose-only
edits when choices are unavailable. Requested limits are independent of declared
ceilings; saving neither clamps them nor grants effective access. All 111 focused
saved/new-draft tests, full type checking, lint/format and build pass. These are
component checks. A later local fixture browser trial uses ordinary empty-context
login, changes all five capability fields through the UI, and verifies read/reload.
A separate original-key API replay passes; it does not claim UI retry. All 36
requests/responses finish without errors, and independent observations of 50 SQL
tables preserve 46 protected families, a null active revision and the inert draft.
All 18 cleanup checks pass, all five owned PIDs are absent and source is unchanged.
The earlier failed trial remains retained. This is no activation, provider or
whole-slice qualification.

One affected native API/PostgreSQL criterion now verifies saved capability
revision and exact replay, including all five edited fields, preservation of other
capabilities and immutable predecessors. Independent database and cleanup checks
pass on its frozen candidate. This is one API/storage criterion, not a complete
suite, capability browser journey, activation or execution qualification.

## Durable configuration checks

Send the exact saved `expected_revision` and `candidate_digest` to the validation
route. Current content/project authority and `project.agents.manage` are required,
including on replay. The single retry header uses `[A-Za-z0-9_-]{16,128}`. The API
resolves an exact authorized receipt before new head or configuration checks;
a changed request under that key conflicts. A fresh key requires the current
revision/digest and a draft or validated head distinct from its active revision.

The check preserves settings, revision, candidate digest, creation identity and
active predecessor. It atomically updates only diagnostic state/blockers and the
existing operation receipt. The receipt retains a private `record`/`check` envelope
with exact checked identities; only the original `AgentDefinition` projection is
returned publicly. Retrying after a successor revision or a changed startup
candidate returns the original projection without reevaluation or head mutation.
Authority and expiry are rechecked after lock waits and before commit.

Validation acquires the head lock before reading the joined immutable revision.
This keeps a concurrent revision commit visible after the wait: an old expected
revision conflicts with `409`, while a matching successor can be checked.
Controlled database regressions use the product revision writer, observe its
lock blocking the waiting command, and inspect the actual revision consumed by
validation and activation. Fixture commit scheduling and an inert authority
callback limit these regressions to the function owner; HTTP authorization and
successful activation need their separate evidence.

One optional protected startup candidate is authenticated through both original
configuration/release signature chains. It must exactly match the supplied
DeploymentProfile, origin, environment and release. See the
[startup configuration input](agent-authoring-options.md#authenticated-validation-candidate).
Missing candidate input produces `configuration_unavailable`; invalid configured
input fails startup before pools or credential owners are opened.

Diagnostics are sorted, unique codes: `configuration_unavailable`,
`configuration_reference_invalid`, `safeguard_limits_invalid`,
`requested_budget_exceeds_profile`, `model_authority_unavailable`,
`installation_authority_unavailable` and `capability_authority_unavailable`.
The current model resolver is absent, so every check remains `draft`, even when
both signatures and exact references pass. Selected installation/capability
references keep their independent blockers. Requested cost, duration and child
counts are checked against their corresponding signed ceilings without clamping.
Model calls are not equated with model steps or tool calls. Validation starts no
provider, custody, tool, workspace, Run or schedule operation.

## Verification

```sh
uv run --locked pytest tests/unit/test_agent_drafts.py
uv run --locked pytest tests/integration/backend/test_agent_drafts.py \
  tests/integration/backend/test_agent_profiles.py
uv run --locked python scripts/smoke-wheel.py
```

The integration trials use disposable PostgreSQL, the actual HTTPS API, a
controlled signed issuer and independent SQL observations. Author grants,
revocation/suspension injections, a synthetic active predecessor and large-data
clones are explicit fixture setup; they do not prove administration or activation
workflows. Checks cover CAS/concurrent retries, rollback without receipts,
immutable predecessors, forced isolation, release provenance, byte-bounded pages
and current authority. A 101-document trial observes two fetched documents for
a large one-item page and verifies cursor cleanup.

The scalar-admission unit controls use the actual route and receipt owner with
isolated storage. HTTP/SQL regressions cover fresh and historical integral-float
rejection, current authorization before semantic rejection, and safe-integer
successor refusal without partial effects. The ceiling case explicitly clones a
valid revision to a synthetic maximum head and active predecessor; it does not
claim a long revision history or activation. Existing concurrent retry and
revision-CAS trials remain separate from that fixture boundary.

This evidence covers local draft persistence. Successful complete configuration validation still needs current model/tool
authority; the implemented initial check preserves its missing-authority blockers.
Seventy-eight focused UI/client tests cover the saved-draft workflow and mutation
timing boundaries. These workflows also pass in the final 495-test frontend run,
including model-create and path-identity guards.
A controlled
Playwright trial with declared synthetic API responses exercises one CAS save,
preserved capabilities, required headers, a 390px viewport, keyboard order,
area navigation and sign-out teardown. Later timing and stale-projection guards
are covered by component tests. This is not a browser-to-database trial or full
accessibility qualification.

The new-draft editor passed a 661-test frontend run. After a final equivalent
path-character check cleanup, 67 focused tests, type checking, production build,
lint and independent review passed. Cases cover profile and Custom construction,
explicit numeric bounds, scoped options, exact success validation and uncertain
creation.

A separately frozen production frontend passes a real local HTTPS/API/PostgreSQL
trial for one create, saved-list refresh, detail and full reload with explicit
project reselection. Independent SQL verifies one head, revision and receipt,
exact settings and digests, draft state, null active revision, unchanged
authorization/audit state and zero execution records. The 390px layout, empty
browser storage, source/asset stability and exact owned cleanup checks pass.
An earlier runner expected an internal blocker code instead of its readable UI
text; that failed trial is retained. Only the runner expectation changed before
the fresh trial. This uses a controlled signed issuer, explicit test configuration
and harness-served static assets at the actual API origin. Full W-01, complete
authoring, deployed ingress, accessibility, provider execution and deployment
remain open.

## Configuration-check native evidence

The seven declared API/PostgreSQL criteria pass in one fresh frozen trial with
complete ownership handoffs, exit zero and independent resource/process/listener
absence checks. All 53 memory observations are normal and monitoring joins.
The preceding run retains seven passing test bodies but a failed cleanup lifecycle,
forced controller disposal and an unjoined monitor. Only its private signal/handoff
observer was repaired; no product fix is claimed. These scoped checks do not prove
successful activation, complete backend acceptance or the whole authoring slice.

## Selected activation-admission boundary

The next implementation adds the declared activation operation's current-authority
and exact candidate checks. Unavailable authority returns HTTP 409 without changing
draft, active predecessor, diagnostics or the existing validation receipt, and
without creating an activation receipt or work. Positive activation remains
unavailable until its actual current model and selected-resource authority owners
exist. This selection is not an implemented or qualified activation claim.
