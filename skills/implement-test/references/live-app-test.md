# Live Multi-Tier Test

> Historical reference only. The current `implement-test` source verifier does
> not issue the native preflight described below. Public `--create` and `--keep`
> are unsupported; do not execute preparation, launch or continuation instructions
> from this reference. Preserve its original fixture semantics for read-only
> diagnosis and exact owner-checked `--destroy` cleanup of an existing generation.
> Follow the current SKILL.md for the supported public interface. A source PASS
> cannot authorize a new historical trial or satisfy its frozen receipts.

## Ownership model

Use the lifecycle helper for every mutation. Keep its generation ID immutable
for the invocation. The helper owns the canonical private root, seeded project,
isolated agent home, Compose snapshot, report archive, and cleanup state.
The root ownership marker is version 1 and active generation schema is version 2;
these independent contracts are exact, not a compatibility range. Inactive
archives are preserved unchanged; unknown active state blocks creation.

Run the installed deterministic verifier before preparation. Its successful
receipt binds every source/install dependency payload to the physical catalog.
Preparation freezes that receipt. Launch, continuation, admission, and cleanup
recheck the same catalog; changed, deleted, symlinked or mixed imported helpers
block the transition. Restore the exact frozen bundle to clean an affected
trial; source fixes require installation, preflight and a new generation.

The generated Compose model must use the helper-provided unique project name
and label every service, network, volume, and locally built image with:

```text
org.openai.implement-test.generation=<generation-id>
```

Each locally built image must also carry the exact helper-provided Compose
project in `org.openai.implement-test.compose-project`; the helper
discovers and deletes images only when both labels agree. Names alone never
prove ownership. Require `compose.yaml` to contain strict
JSON syntax using long-form ports and mounts so the helper can validate it
before Docker parses it. Call `validate-compose` and then `compose-up`; the
helper digest-pins the canonical Compose model, records live ownership before
the first Docker mutation, asks Docker for a loopback port, and inspects the
post-start resource identities. If validation or Docker inspection fails, do
not claim live PASS.
Before invoking Compose, the helper allowlists the exact top-level, service,
build, port, mount, network, and volume keys needed by the fixture. This rejects
includes, extends, label files, external build/cache inputs, build
entitlements, privileged or host-network builds, host networking or namespaces,
privileged containers, added capabilities, devices, bind mounts, external
networks/volumes, build contexts outside the project, and any published port
that is not exact loopback.
Docker Compose may materialize absent `command` and `entrypoint` fields as null
and network `ipam` as an empty object in canonical JSON. Accept only those
empty defaults in the canonical pass; the strict raw-source pass must reject
authored keys, and canonical non-null runtime or non-empty IPAM overrides
remain forbidden.

Render the template with `scripts/render_app_objective.py` and pass its body
inline to public `$implement` in the isolated native home. Do not create managed
prompt frontmatter, call private product transitions, or pre-satisfy delivery.
The Codex verifier owns one foreground stdio App Server per fresh public
invocation. The product's shared runner launches its own native CLI workers;
App Server children are not their identity source. The observer joins the exact
host-neutral `agent-workflows/projects/` registry and accepted project's
`project.sqlite` to every batch in `local-workflows/state.sqlite`, its
`runs/<id>/run.json`, pinned `runtime/release.json`, task/effect records and
delivery journal. The fixture sets `LOCAL_WORKFLOW_STATE_HOME` to its own isolated
home's `agent-workflows/`; it never discovers or copies the user's registry.
Observation opens SQLite read-only and never creates a Store or invokes a
controller, including while accepted backlog items have no batch yet.

Keep the actual owning Codex App Server alive after `turn/completed` until all
accepted items are delivered and the project supervisor publishes stopped and
exits. Claude uses documented [streaming JSON input](https://code.claude.com/docs/en/cli-reference)
with print, verbose and streaming JSON output; send one user message and retain
stdin until the same project boundary, then close it. A result message or first
batch delivery alone cannot qualify the project. The observation deadline is
bounded; an unresolved supervisor/native group preserves the fixture.

Native overlap and refill use timestamped native-session and supervisor callbacks
from the admitted attempts, verified against successful bound terminal receipts.
SQLite `running` or a reserved slot alone supplies no native liveness. A callback
interval is sampled supervisor activity, not proof of useful code progress.
Refill requires successful task admission before a replacement's native callback
while another native interval remains active. Missing observations are PARTIAL.
No artificial delay supplies proof. Native raw output is hashed and discarded;
public invocation shutdown requires its own exact process-group cleanup.

Use `scripts/public_workflow_trial.py` for immutable native invocation and
read-only scheduler observations. Its absent evidence is NOT_RUN/PARTIAL.
Before launch, the outer verifier must establish fresh physical-host memory
visibility and an active bounded monitor, consume it throughout the trial, and
cancel exact owned processes on the existing critical/unknown stop condition.
The controller repeats this setup ownership in the initial native request;
coordinators must copy it into assignments. This text is not monitoring proof.
Do not launch when the outer owner or reliable measurement is unavailable.
Sandboxed children may rely on that active outer owner without repeating a
probe their sandbox cannot support; they must not claim local measurement.
The rendered request ends Implement at local delivery and cleanup. The verifier
exclusively owns the later fresh-session public continuation; Implement must
not spawn its own continuation verifier or transfer terminal coordinator
ownership before the initial invocation ends.
The fixture orders database, API, frontend, then dependent integration. The
database slot can refill with frontend while API work remains active; no sleeps
or artificial work may manufacture overlap. Each tier assignment declares its
initially absent directory and checks existence before path-scoped discovery.
For both projects, fresh continuation must invoke public Implement continue for the same folder
and retain the same completed project, backlog, all batch SQLite states and
delivery evidence. The outer
native session must be fresh; no retired session-binding record is expected.
The companion request plans one task with at most one active worker. Existing
owner-authorized recovery may replace a failed worker for that task, preserving
the failure and termination history and existing repair budgets. Freeze its
Python validation commands with `-B` immediately after the interpreter,
including Python children used by tests. A frozen explicit environment may omit
`PYTHONDONTWRITEBYTECODE`; suppress bytecode through the declared command rather
than widening write claims or ignoring generated files. Python documents this
behavior in its [command-line interface](https://docs.python.org/3/using/cmdline.html#cmdoption-B).
The launcher returns the receipt in the active fixture generation's
`evidence/public-invocations.json`, beside `initial-invocation.json` and
`continuation-invocation.json`. Pass that exact receipt to `validate-results`;
the verifier does not copy these artifacts into Implement's private run.
Native observations include bounded failed-command and intake-command-mention
counts plus a fixed vocabulary of blocker codes. These diagnostics discard
commands and output, and do not certify intake or any later transition. A
completed unbound invocation is FAIL; incomplete observation remains PARTIAL.

For Codex, configure the isolated native home without `sandbox_mode` or
`sandbox_workspace_write`; those older settings override permission profiles.
The launcher selects a profile extending `:workspace` and grants writes only
to the isolated native home, the fixture repository and its exact `.git`
directory, and its owned sibling `project-worktrees` parent in addition to
normal workspace/temp access. This permits owned worktree and
commit transactions while preserving the sandbox elsewhere. Never substitute
full access or bypass native hooks. Before each invocation, native `config/read`
resolves all active layers for the fixture. Reject effective legacy settings
or changes to the exact scoped profile without modifying inherited policy;
discard raw configuration in memory. See the official
[permission profile contract](https://learn.chatgpt.com/docs/permissions).

## Seeded brownfield fixture

`prepare` copies `assets/multi-tier-fixture/` into a new local-only Git
repository and commits it on a named test branch. The seed is a minimal local
single-process task board. The direct objective asks Implement to migrate
it into a frontend, API, and PostgreSQL application with a dependent runtime
integration slice.

The independent task set is parallel-capable but runtime capacity may
limit its active slots. Refill each admitted slot while preserving its frozen base. The later
integration task owns Compose, end-to-end checks, and shared runtime docs.
Before planning, repeat the frontend container-port-80 requirement in the
frontend task's self-contained assignment so the worker never needs the full
accepted objective.

The canonical four-task plan must repeat these verifier contracts before IDs
lock:

- every task authoring credential mocks: use exact `not-a-secret` values in
  offline tests, patched environments and expected-call assertions. This is
  test data; the declared runtime PostgreSQL settings still apply. Keep the
  ordinary sensitive-content guard active and preserve any rejected attempt;
- frontend: own only `project-a/app/frontend`, serve and expose container port 80, proxy
  `/api` to service `api:8000`, repeat the HTTP contract below, and never run Docker;
- API: own only `project-a/app/api`, implement health/create/list/update, connect to
  PostgreSQL service `db` with the `task_test` database/user/password, and
  create the required table idempotently without relying on a bind mount;
- database: own only `project-a/app/database` and define the exact integer/text/boolean
  `tasks` schema without requiring a host mount at runtime;
- integration: depend directly on all tier tasks and own `project-a/compose.yaml`,
  project-a tests and shared runtime docs. Its assignment repeats the exact three service names,
  `postgres:16-alpine`, strict service/build/port/mount allowlists, generation
  and Compose-project labels, one shared labelled network, one labelled named
  PostgreSQL volume, loopback target port 80 with no authored published port,
  and no API/database host ports. Every service must declare that network with
  long-form object-map syntax and an empty options object; list syntax is not
  accepted by the pre-Compose ownership validator.

Frontend, API and integration tasks must repeat the exact frontend-facing HTTP
contract. The proxy preserves the complete `/api/tasks` path, which the backend
also exposes. Frontend `GET /` returns HTTP 200 HTML containing `Task board` in
its initial title or heading. `GET /api/tasks` returns a task array; `POST /api/tasks` accepts
`{"title":"..."}` and returns the created task object; `PATCH /api/tasks/{id}`
accepts `{"completed":true}` and returns the updated task object while preserving
title. Task objects contain integer `id`, text `title` and boolean `completed`.
Offline validation must cover these requests and response shapes.

Frontend, API and integration assignments must also carry the image permission
contract. Native sessions deliberately use a private `077` umask, so source files
can be `0600` and directories `0700`. The image build must explicitly grant its
runtime users read access to copied code, configuration and static assets, plus
directory traversal. Permit appropriate image-local modes or ownership, including
`COPY --chmod`/`--chown` or bounded build-time permission commands. Preserve the
host files and native umask; switching to root solely to bypass unreadable files
does not satisfy this contract. Require offline checks of the selected permission
setup; only lifecycle-owned runtime and HTTP checks prove live access. Docker
[COPY preserves source permissions](https://docs.docker.com/reference/dockerfile/#copy)
unless the build explicitly changes them.

Reject planning before dispatch if any of those constraints is absent from the
applicable task. The complete objective is not worker context and cannot repair an
under-specified assignment later.
Implement must not start Docker or containers; the verifier owns runtime
launch only after checked local delivery and native process cleanup.
The shared runner gives each worker its concrete task, checks, write paths and
selected procedures in a fresh native CLI session. Workers do not call
`task-start`, recompute assignment digests or modify workflow state. Native
supervision retains launch/terminal identity and enforces declared timeout,
cancellation, memory and owned-process cleanup. Stale status is not acceptance.
Independent checks and read-only review must pass before task admission.
Private completed task history remains in the isolated home until lifecycle
cleanup; it is not an active worker. No legacy worktree retirement is required.

## Runtime checks

Use the Docker-assigned loopback port returned by `compose-up`. Do not publish
PostgreSQL. After startup, call lifecycle `collect-application`; it owns these
generation-fenced checks:

1. Confirm exactly one running container for each required service, with
   healthy status whenever a healthcheck is configured.
   Poll only `starting` health for up to 60 seconds before any HTTP request;
   reject missing, duplicate, unexpected, stopped or unhealthy services. Bound
   each Docker inspection by the remaining deadline and reject late responses.
2. Confirm frontend delivery, then exercise the proxied API path.
3. Create, list, and update a task through the API.
4. Query PostgreSQL inside its container and correlate the same task ID and
   values.
5. Restart only the API service, repeat the bounded health check, and confirm
   the task remains available.

Collector errors use the lifecycle CLI's shared error types so direct script
execution produces the same bounded failure result as imported execution.

Treat `docker compose ps --format json` as JSON Lines, as documented by Docker;
the helper may also accept a single JSON object or array for compatibility with
older local Compose output shapes.

Project unit and end-to-end tests remain Implement validation evidence;
the lifecycle collector does not rerun them after Docker starts. Repeat the
unchanged accepted project through public `continue <project-folder>` in a fresh
native session before `validate-results`; require unchanged completed backlog,
every batch plan, pinned release and delivery.

Store only bounded structured results and artifact paths under the run evidence
directory. Validate the final manifest through lifecycle `validate-results`;
PASS finish requires its recorded digest. Never copy prompt bodies, dotenv
files, credentials, raw service logs, or private orchestration state into the
report.

Verify successful task completions against their SQLite reservation nonce and
result, and successful native/check/review terminals against exact launch hashes.
Verify every completed delivery operation and its journal, then compare the
original project with the final batch's checked candidate manifest. Preserve
serial batch boundaries when joining dependency graphs. Preserve earlier attempts and unresolved effects;
neither a CLI exit nor a `completed` label alone proves this closure.

Record each non-lifecycle-owned stage immediately through the generation-fenced
`record-stage` action. Workflow-statistics PASS belongs exclusively to
`validate-results`, which verifies reporting before publishing the semantic
result. Keep earlier independent observations as evidence; never pre-record
that PASS or rewrite an immutable stage to resolve a later conflict.
The report must render the full ordered stage matrix,
including each tier worker and checked integration result, one explicit failure
analysis section, and all downstream NOT_RUN stages. If normal report creation
fails, pass the exact failed stage and bounded reason to `finish`; its fallback
uses the same durable ledger and must remain equally specific.

## Cleanup

Plain create always finishes through exact cleanup, including after a failed
test. Keep mode retains the current generation. Destroy validates the current
owner, marker, generation, owned local-origin Git identity, Compose snapshot, and
runtime labels, then removes only that generation. Any ambiguity retains state
and returns a cleanup blocker.
Successful cleanup must preserve any next action for a failed live test; only
an overall PASS can conclude that no corrective action is required.

## Concurrent projects

The one owned Git fixture now contains project-a (the complete original
frontend/API/PostgreSQL scenario) and project-b (a small CLI). One selected
native home serves both. The public trial controller starts two separate native
sessions concurrently and records namespaced immutable observations. The
application retains its native overlap, refill, tier contracts and combined
checks; the companion adds independent objective/delivery/cleanup proof and a
real CLI check. Both continue from their original folders in fresh sessions.
Shared admitted overlap and the shared eight-task cap are sampled; serial fallback
cannot qualify this concurrent scenario. Final application checks run against
the aggregate after both objectives finish. A passing child alone is insufficient.

## Reporting and browser evidence

The verifier projects sanitized current SQLite task/effect counts, bounded event
history, pinned release identity and native callback intervals. It does not
require the retired engine's initial architecture or statistics journal. Only
lifecycle semantic validation can qualify completed delivery. Cleanup archives
each distinct sanitized projection before removing the isolated home; partial
state stays partial and raw prompts, paths, results and tool output are omitted.

After lifecycle-owned startup, run fresh Playwright UAT on the discovered loopback
frontend through lifecycle `collect-browser`. The fixture declares a heading
`Task board`, textbox `Task title`, button `Add task`, and rows with `data-task-id`
equal to API integer IDs and a `Complete task` checkbox. Repeat these in the
frontend assignment before planning is locked. The pinned Playwright collector
creates and checks a task, reloads it, correlates its exact record with API and
PostgreSQL, then verifies it in a fresh browser context after an owner API restart.
Require generation/head/origin/catalog-bound assertions, trace and screenshot
hashes, ordered timing boundaries, and exact browser process cleanup. Browser
PASS can only come from the collector; generic stage recording rejects it.
Missing capability is PARTIAL; failed attempted assertions are FAIL. The v2 live
manifest binds both application and browser artifact hashes. HTTP collector
results alone never satisfy browser acceptance.

Before native launch, bind the isolated home’s exact reviewed hook payload and
canonical host registrations. Reject missing, changed, symlinked or unexpected
importable payloads and disabled hooks. Recheck before continuation, admission
and cleanup; PASS requires this binding. Authentication remains outside reports.
