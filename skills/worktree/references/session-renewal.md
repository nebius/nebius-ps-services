# HQ and coordinator recovery

`$sdlc-start continue [project-folder]` discovers the selected logical project and
its active run. The folder defaults to the current project. The caller is HQ;
no user-supplied session identifier or old conversation is needed. HQ and the
execution coordinator always occupy separate native sessions, including fresh
starts. This is a laptop-local skill protocol with files and existing native
tools; no daemon, database or scheduler is installed.

## Roles and retained work

HQ owns user communication, shared skill repairs, installation and its declared
post-install watch. The coordinator owns execution, failure classification,
repair accounting, checkpoints, runtime adoption and delivery. Rebinding HQ only
advances its generation. It leaves a healthy coordinator, worker grants, paused
checkpoint, repair history and resource charges untouched.

Use actual native tools to find the coordinator whose identity matches the stored
hash. Read its current status and capability. Idle, unloaded, an expired heartbeat
or a missing PID is not proof of termination. Plan Mode establishes incapacity
for execution, not termination or permission to bypass host restrictions. Reconnect
a healthy coordinator and relay the accepted continuation. Replace only an
observed ended, crashed or incapable coordinator. A replacement that fails during
recovery can itself be replaced through the same journaled protocol.

A separate coordinator is part of the accepted workflow. Use only a host launch
capability whose invocation requirements are met. Preserve current effective
model, permissions and original project cwd. Native UI parentage is not workflow
authority. Never fabricate a native identity or substitute a worker for the root
coordinator. An unavailable launch capability remains an exact capability blocker.

## One continuation index

The private continuation owner retains bounded, provider-tagged native routing
handles for the current coordinator and every HQ generation. `hq-status` exposes
these only to a current HQ/coordinator; public status omits them. Route native
read/send calls using these handles, checking their identity against the role hash.
A retained run initially lacking a handle needs an actual native observation with
an exact hash match; ambiguity stays pending. Never ask the user to supply an ID
or treat recent-thread enumeration as a durable reverse index.

A new HQ inherits pending support requests, installation evidence and any watch
declared in the referenced qualification review. Read prior HQ routing and native
effects before reusing an isolated source checkout. Unknown source writers stay
pending; their disappearance from the current conversation proves nothing. Use
the existing support, runtime and repair owners to establish completion.

`continuation/current.json` binds independent HQ/coordinator generations and the
active launch. It references the existing owners for checkpoint/factory/steering,
worker and support assignments/results/termination, author and preflight custody,
evaluator/UAT receipts, runtime/resource claims, repair accounting, paired specs,
delivery and cleanup. Owner records remain authoritative. Refresh and verify their
inventory; a missing index entry never establishes that an operation is absent.

The index retains obligations and evidence references, not copied conversations or
many independently editable handoff summaries. Immutable claim and verifier
receipts retain original producer identity and code. A handoff creates no new
repair allowance, resets no elapsed-time accounting and replaces no failed trial.
The successor reconstructs context from accepted intent and owner records.

## Public intake and private owner sequence

The following are private helper operations, not additional public skill flags.
Use `worktree/scripts/workflow_intake.py --owner agentic-sdlc` with actual native
identity. HQ starts with `accept --project-root PROJECT --objective CANDIDATE`
or `continue --project-root PROJECT`. The latter defaults to cwd when omitted.
`status` and `observe` are read-only; they do not bind a new HQ.

1. Read the returned role, generations and run directory. On a fresh run, HQ
   remains the sole supervisory role until a coordinator claims. No product
   checkout is authored by HQ. On an existing run, inspect its coordinator with
   native tools and submit `hq-observe --run-dir RUN --generation HQ_GENERATION
   --candidate OBSERVATION`. The observation contains exactly `schema`
   (`workflow/coordinator-observation-v1`), `session_sha256`, `native_session`
   (the actual observed native identity), `status` (`healthy`,
   `ended`, `crashed`, `incapable` or `unknown`), `source` (`codex-native` or
   `claude-native`) and a digest of the retained native evidence. This is a
   recorded HQ observation, not independent host attestation by the helper.
2. For a healthy coordinator, relay continuation and let it use private
   `coordinator-resume --run-dir RUN`. No successor launch or run-wide quiescence
   is needed. Preserve its generation and active workers. If historical custody
   needs recovery, that same coordinator uses `coordinator-recover --run-dir RUN`
   without a replacement launch, then the narrow adapters below.
3. For fresh or observed replacement work, call `hq-arm --run-dir RUN
   --generation HQ_GENERATION`. Only `LAUNCH_ONCE` authorizes one native creation.
   A repeated call returns `RECONCILE_LAUNCH`: locate the original native creation
   and nonce, even after HQ loss. Do not launch again on ambiguous acknowledgment.
4. Launch a fresh coordinator in the original project. Give it the run directory,
   launch nonce and this reference. Its initial task is identity-only startup;
   it waits for binding before claiming and performs no product work. Record the
   actual creation response with `hq-bind --run-dir RUN --generation HQ_GENERATION
   --nonce NONCE --target-session OBSERVED_ID`. The observed ID is an internal
   native-tool result, never a required user argument.
   If that bound child ends, crashes or is incapable before claiming, HQ may use
   `hq-retire-launch --run-dir RUN --generation HQ_GENERATION --candidate FILE`.
   The candidate contains `nonce` and an `observation` in the same native format
   above, naming that exact bound child. This archives the failed launch and
   restores its previous launch eligibility without changing the coordinator,
   workers or budgets. Repeating the exact retirement finishes an interrupted
   write. A retired child cannot claim or be reused. An unbound/unknown launch or
   any partial claim journal stays fenced for its existing reconciliation owner;
   do not retire it or launch another child.
5. The new coordinator calls `coordinator-claim --run-dir RUN --nonce NONCE`.
   Only that bound identity may claim. The role transition is journaled before
   changing execution ownership. Stale HQ/coordinator effects fail; retired
   identities cannot be recycled. Claim replay completes its original write cut.
6. The successor reads the index and reconciles each pending effect through its
   owner. Healthy issued workers may finish; unknown writers stay pending. New
   allocations, author bodies, attempts, integration and delivery remain fenced.
   Do not kill workers or infer quiescence from a timeout to complete recovery.
   A supported retained run without a runtime pin may inspect admitted historical
   assignments through the recovery inventory's bounded read-only scope. It
   authenticates their frozen helper identities without executing those helpers;
   active or reserved writers still prevent this pre-adoption path. Ordinary
   assignment validation and execution continue to require the runtime pin.
7. After required custody and resource reconciliation, runtime qualification and
   owner checks, use `recovery-finish --run-dir RUN --generation COORDINATOR_GENERATION`,
   then `coordinator-resume --run-dir RUN`. After ordinary continuation succeeds,
   that owner journals an exact paused-to-running global checkpoint publication.
   It retains the original checkpoint, counters, evidence and repair pointers;
   later pause/cancel or inconsistent projections reject before ordinary intake.
   Interrupted writes replay the same journal, including after HQ replacement.
   An unresolved human gate remains blocked. Current basis/steering and all ordinary
   phase gates still apply. Initialize phase state only for a genuinely fresh
   accepted run, through `sdlc-start/scripts/initialize_phase.py`.

HQ records later pause/cancel intent through `hq-control --run-dir RUN
--generation HQ_GENERATION --control pause|cancel` and relays it to the existing
coordinator control owner. Later controls take precedence over earlier continue
intent. Never clear paused checkpoints or budgets by editing JSON.

## Qualified recovery and source repair

Recovery code is distinct from the original producer. Package the reviewed source
with the existing installer/runtime bundle owner. HQ calls `hq-qualify-verifier`
with its generation and a candidate containing `version` and a run-relative
`review`. The review uses `workflow/recovery-verifier-review-v1`, the same version,
and actual passed tests, compatibility and outcome evidence. The immutable verifier
receipt does not adopt an execution runtime or authorize a new body.

- `recovery-author-close` takes the coordinator generation, exact operation,
  original native reference and private original producer source. The producer
  bytes must match the original invocation pin; retain them under
  `continuation/producers/`. The qualified verifier checks the original terminal
  chain, body, candidate, child custody and composed role ancestry. An exact
  host `aborted before dispatch` envelope may be skipped only for an authenticated
  empty poll in that original chain. It cannot prove initial invocation or exit.
- `recovery-author-reconcile` closes an original caught nonzero terminal through
  the same verifier and producer proof. It preserves the failed result and exact
  unchanged/published file effects; abrupt death without the original complete
  result remains unknown and cannot authorize a replay.
- `recovery-drain` takes an exact issued task result and termination observation.
  Existing ingestion, finish and admission owners retain issuer, assignment,
  attempt and native evidence. It cannot allocate, retry or integrate. A changed
  product basis still needs its existing qualification owner; recovery creates no
  PASS. Verification reads original helper identities from the retained immutable
  runtime bundle while independently checking current product inputs. A qualified
  verifier does not replace that producer. Exact terminated-worker leases may be
  released through the same task-scoped capability before result admission.
  Corrective tasks carry `regression_oracle_evidence` for the exact original oracle;
  the ordinary finish validator still rejects missing or changed evidence.
- `recovery-adopt-runtime` uses the existing reviewed adoption candidate and
  quiescence checks. It preserves pause, plans and budgets. Missing unregistered
  workspaces and unsupported retained shapes are not silently converted.
- `coordinator-request-support` references an already charged repair dispatch and
  exact source files. HQ uses `hq-allocate-support-repair` and
  `hq-seal-support-repair` with its generation. The source checkout is isolated;
  these operations grant no runtime adoption, product mutation or repair closure.
  Package the sealed source through `python3 -B worktree/scripts/workflow_runtime_install.py
  --run-dir RUN --operation REPAIR --hq-generation HQ_GENERATION`. Packaging
  authenticates the same request and revision, including a retained missing-pin
  bootstrap; activation/adoption is a separate coordinator operation. Return exact
  reviewed evidence to the same accounting owner.

Keep evaluator, UAT, canonical-spec, promotion and cleanup journals with their
existing owners. Observe uncertain external effects before retry. Preserve original
plans, candidate trees and every failed receipt. An index or successful verifier
installation is not proof that those owners completed their effects.

Recovery completion may retain a fully prepared allocation that never launched.
The task owner must prove its exact assignment and reservations, untouched task
state, absent native/effect records, and clean registered checkouts at their
expected heads. Project and execution locks cover the check and readiness write.
Partial preparation and contradictory evidence remain blocked; no task, slot or
attempt is reset. Fresh intake retains deferred capacity admission, and a prephase
outer lease must pass its existing owner validation. Ordinary launch checks still
run after recovery. Generated Python helper argv disables bytecode writes before
imports; execute the returned argv without dropping interpreter options.

HQ records a later pause or cancellation with `hq-control`. The coordinator uses
`coordinator-control` to consume exactly that retained request through the existing
pause/cancellation owners, including while ordinary execution is blocked. A new
continue may supersede pause; cancellation must first be reconciled by its owner.

## Evidence and host boundaries

Local and fresh-process tests establish file/role/journal behavior. Installation
parity establishes shipped bytes. Native qualification separately observes a fresh
session, exact claim, stale-role denial and a successful owner operation. Retained
application recovery is separately authorized work, not a disposable release trial.

Codex App Server `thread/start` creates a fresh thread; resume/fork restore or copy
history. A turn interrupt is not proof that external descendants stopped. Use only
available native controls, preserve effective permissions, and never copy login or
trust state to qualify a disposable installation. Laptop shutdown, missing network,
credentials or host capabilities remain real operational boundaries.

Source: [Codex App Server](https://learn.chatgpt.com/docs/app-server#api-overview).
