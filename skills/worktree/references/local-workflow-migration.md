# One-off local workflow migration

The shared runner refuses new work when a matching previous-engine project has
an active retained run. It reports `migration-required`; it does not invoke old
execution helpers. Migration is a separate, explicitly authorized cutover. The
root owner prepares its evidence and imports the resulting work into the new
runner. This module does not start workers, import acceptance, install skills,
publish commits, clean archives or release retained claims.

## Owner and sequence

1. Observe the old run and its exact current records. Resolve every native
   writer, owned job and descendant through the original owners and host tools.
   A finished CLI, an idle native session or an old heartbeat alone does not
   prove that work stopped.
2. Have the existing authenticated HQ owner record its actual cancellation
   intent. Preserve its returned result. The importer requires the resulting
   `continuation/current.json` control; it never fabricates that transition.
3. Prepare a private manifest and review its delivered history, incomplete
   candidates, original budgets and outstanding obligations. Call `prepare` to
   freeze the exact selected JSON preimages. Retain the returned artifact digest.
4. Obtain fresh host-native and job observations. Bind their original evidence
   files and the observing HQ identity to the prepared artifact. Call `cutover`
   from that same authenticated host session.
5. Verify the returned receipt and the preserved originals. The root can then
   initialize the new runner with those incomplete candidates and remaining
   budgets. Checks and independent review still apply. Migration itself gives
   no completion, delivery or acceptance credit.

The supported cutover addresses an unbound launch reservation: `mode=launching`,
`state=reserved`, null native/session target, no embedded claim and no claim,
completed-launch or retired-launch journal for its nonce. A bound or claimed
launch requires its actual owner's recovery first. Do not invent a failed child
to satisfy the older bound-launch retirement procedure.

## Bounded detection

`local_workflow.legacy.detect(project, agenthome)` reads immediate project
directories under the selected agent home's `implement` and `sdlc-runs` indexes.
For a matching `project.json`, it reads `active-run.json` and that run's
`run.json`. It does not search candidate trees, archives, Git history or prior
proof graphs. Each immediate index has a 4,096-entry limit; malformed matching
identity records fail closed.

The result contains `status`, `runs` and `migrated`. Active retained runs produce
`status: migration-required`. Completed legacy runs do not require migration.
A migrated run requires its exact completion receipt; a fence published before
that receipt remains `migration-required` with state `migration-incomplete`.
The new runner's current index remains authoritative for new execution. The old
project index is preserved.

## Ordinary paired publication after migration

After an authenticated completed migration, the explicit
`scripts/retire_spec_publication.py` owner retires the old Git-common
specification-publication lease. It requires the exact canonical project,
original binding digest and completion-receipt digest, then checks the
project/index/run, completion receipt and cutover-journal digest.
It does not reopen execution or traverse acceptance history.
If a replacement project is registered, its exact configuration and read-only
SQLite projection must show paused or completed state, no planning, running or
unknown items, and no unfinished amendment. Missing registered data fails closed.
An unregistered replacement does not require SQLite.

The publisher rejects known historical workers and explicit old workflow
objective/basis authority. A fresh session uses the same ordinary paired-owner
authorization model as a project without a legacy lease; CLI identity alone
does not prove that the host session is a root agent. Host instructions and the
lead's assigned worker scope remain binding. This is not a permanent grant to
the migration HQ or a new native-role registry.

The retirement owner rechecks migration, native identity, worker inventory and
replacement projection before publishing one immutable adjacent retirement
receipt. The original binding remains unchanged; exact replay is idempotent.
The old register/publication paths cannot reactivate a retired binding.
Subsequent ordinary publication checks only the original local binding, its
retirement receipt, current native exclusion and Git/document preimages. It
loads no historical engine, catalog or SQLite database. Unknown or active
bindings retain their original owner checks and never gain authority from
missing support.

No migration, task, budget or acceptance record is changed. During the one-time
retirement only, SQLite is opened with `mode=ro` and query-only settings, with
current WAL state included; these settings alone do not rule out sidecar
bookkeeping. Preservation claims must name the artifacts actually observed.

## Prepared manifest

`prepare(manifest, private_directory)` accepts a JSON object with schema
`local-workflow/migration-manifest-v1` and the following fields:

| Field | Required content |
| --- | --- |
| `project_root` | Absolute resolved original or logical project folder. |
| `old_run` | Absolute resolved legacy run folder. |
| `expected_records` | Explicit `{path, sha256, mode}` rows for current JSON records. Paths are absolute and permission modes are integers. |
| `expected_absences` | Explicit absolute paths inside the old run that must remain absent. |
| `native_sessions` | Exact SHA-256 identities of all relevant native sessions, including the current coordinator. |
| `delivered_commits` | `{repository, commit, evidence}` rows. Repository paths are absolute; commits are full object IDs; evidence names frozen record paths. |
| `incomplete_candidates` | `{id, root, files}` rows. Each file has a relative `path`, SHA-256, integer `mode` and byte `size`. |
| `budgets` | Original consumed/limit/remaining counters, eligibility and exact source mappings described below. |
| `obligations` | `{id, description, evidence}` rows retaining outstanding requirements, checks, repairs and other unresolved duties. |

The required current records are `run.json`, `continuation/current.json`, and the
parent project's `project.json` and `active-run.json`. Include all other relevant
task, repair, delivery, runtime, checkpoint and candidate-authority records
explicitly. Each obligation and budget must reference frozen current evidence.
The manifest must include the three launch-journal absences for the retained
reservation nonce.

Each budget contains `id`, `consumed`, `limit`, `remaining`, `eligible`,
`evidence`, `consumed_from` and `limit_from`. Each source mapping is
`{path, pointer, measure}`: an absolute frozen record path, a JSON Pointer and
`measure: integer` or `measure: length` for an original attempt array. The
importer checks both values against those original records and requires
`remaining = limit - consumed`. Exhausted budgets cannot be eligible. An
available numeric budget does not establish eligibility: the root must retain
any other stop, uncertainty, deadline or authority constraint. Different budget
units and issues remain distinct; never combine them to renew a limit.

For example, an issue budget can map its consumed count to
`/active_blocker/total_attempts` and its limit to `/active_blocker/attempt_limit`
in the same frozen repair-control record. These are explicit mappings, not
calls into the retained repair engine. Imported task-attempt limits must retain
the original consumption and its separate evidence in the new runner.

Candidate inventories are caller-reviewed explicit selections. The importer
checks each named file's current bytes, size and mode; it does not infer that
the caller selected every necessary file. It does not execute/import those
bytes or treat a candidate as accepted. Delivered commits are checked using a
bounded read-only `git cat-file -t` call with lazy fetching and object replacement
disabled and inherited Git-specific environment overrides removed; no
checkout, ref, index or commit changes occur. Their meaning as delivered work
comes from the retained delivery evidence and the root's review.

Preparation writes `prepared.json` and a preparation lock in a new owned mode-0700 directory,
outside the product, legacy index and candidates. The artifact is mode 0600 and
contains the manifest and byte-exact current-record preimages. The return value
is `{prepared, sha256, status, acceptance_credit}`. Preparation does not mutate
the old run and refuses overwriting an existing prepared artifact.

## Fresh quiescence evidence

`cutover(prepared, quiescence)` accepts the `prepare` result or its absolute
`prepared.json` path. The observation object has these fields:

| Field | Required content |
| --- | --- |
| `schema` | `local-workflow/migration-quiescence-v1`. |
| `prepared_sha256` | Exact digest returned by preparation. |
| `observer_session_sha256` | Current legacy HQ identity, matching the host's `CODEX_THREAD_ID` or `SKILLS_SESSION_ID`. |
| `observed_at` | Timezone-qualified ISO timestamp no more than 300 seconds old. |
| `scope` | `all-legacy-owned-native-sessions-jobs-and-descendants`. |
| `native_observations` | `{session_sha256, state, evidence}` rows covering exactly the prepared native inventory. State is `completed`, `terminated` or `idle`. |
| `job_observation` | `{state: quiescent, evidence}` covering owned jobs and descendants separately. |

Every observation's `evidence` is `{path, sha256}` pointing to an original
host-tool observation file. The importer retains its exact bytes. Generic
`verified: true` or `quiescent: true` assertions do not replace those files.
The root caller owns the observation, coverage and interpretation. Checking
the evidence hashes and HQ session does not independently authenticate a native
provider response, prove complete writer discovery, or make stale observations
fresh. Use actual host tools and preserve their provenance; never synthesize
native outcomes for this input.

## Cutover, crash recovery and preservation

The importer acquires the same legacy project `transition.lock` with an
immediate nonblocking exclusive lock. If another transition owns it, cutover
refuses without waiting or interrupting the owner. Under that lock it compares
every frozen current-record byte and mode, expected absence, candidate file
and delivered commit. It rechecks observation freshness before publication.

It first publishes private `cutover.json` containing exact before/after bytes,
the prepared digest, caller observation and retained native/job evidence. The
only old-state mutation replaces `run.json` with its original fields plus
`status: migrated`, `fence: migrated` and a migration receipt reference. It then
publishes private `complete.json`. These publications are atomic and fsynced.
The ordinary old dispatch fence blocks further product execution; no old owner
may bind or resume the preserved historical launch after this cutover.

`continuation/current.json`, the unbound reservation, old project index,
task statuses, admissions, failures, budgets, refs, worktrees and archives remain
unchanged. The reservation is retained historical evidence, not transferable
authority for a new child. The receipt explicitly records
`acceptance_credit: false`, `budget_reset: false` and
`legacy_claims_released: false`.

After interruption, call the same cutover with its original prepared digest and
fresh quiescence observations. Replay accepts only the exact journal preimage
or postimage of `run.json`; every other frozen input must still match. It can
finish a missing fence or receipt, but never rewrite the original journal or
refresh budgets. Unknown state, changed evidence or any broader postimage
fails closed. A completed receipt can be returned again without rewriting the
fence. Filesystem locks coordinate cooperating owners; they do not authorize
overwriting concurrent changes from another writer.

Each cutover invocation also retains its exact caller observation in a separate
digest-named private file. A replay preserves the original journal's observation
and records the new one separately.

All lists are bounded to 4,096 entries. JSON records are individually bounded
to 16 MiB and collectively to 128 MiB. Explicit candidate files are bounded to
64 MiB each and 512 MiB total. Symlinks and hard-linked evidence files are
rejected. These limits are fail-fast diagnostics, not authority to omit required
evidence. No archive traversal or broad historical verifier is invoked.

## Successor budget admission

`import_metadata(receipt_path, task_budget_map)` is read-only. It verifies the
complete receipt, prepared digest, exact current migrated run fence, unchanged
launch authority and original frozen budget-source values. It does not traverse
archives or candidates, execute Git checks, or regrade delivery evidence.

`task_budget_map` maps new task IDs to original budget IDs. Each mapped budget
must remain eligible and have remaining attempts. One original budget cannot
map to two tasks, and one original consumption source cannot be renamed into
multiple manifest budgets. The complete receipt explicitly retains every budget
and obligation; unmapped budgets stay outstanding.

The return value includes `import_attempts`, `import_budget_evidence` and
`max_attempts`, each keyed by new task ID, plus the receipt digest, project,
retained budget IDs, obligations, delivered-commit references and incomplete
candidate inventory. The successor plan must use those exact cumulative limits,
not add remaining attempts to a new default budget. The runner must bind the
migration receipt atomically to one successor run, including crash recovery;
this read-only helper cannot consume or reserve that authority. Repeated starts
must not multiply the remaining capacity. Every task carrying retained work
needs its explicit budget mapping. New code still requires the successor's
frozen checks and independent review.

## Unstarted verification-context correction

An authorized one-off migration may expose a historical test-harness dependency
that differs from newer delivered tooling. Preserve the newer product/tooling
and bind the original oracle in a separate, explicitly reviewed validation
workspace; do not silently replace accepted files or weaken acceptance criteria.

The internal `revise-migration-checks --run-dir PATH --plan PATH` owner permits
only task goals and verification argv to change before execution. It holds the
ordinary execution lock and requires an imported run with no controller owner,
new attempts, claims, operations or cancellation. Imported counters remain prior
spending. Task identities, write paths, dependencies, requirements, milestones,
limits, capture and pinned release stay unchanged. One SQLite transaction retains
the complete original/effective plans and capture identity with their projection.
The original intake reservation remains historical; use continuation of the same
run, never another intake to renew its budget. This is not an active-run upgrade
or permission to revise checks after a failed product attempt.

## Qualification

The focused migration suite uses disposable private JSON states and real
temporary Git repositories. It exercises lock contention, content/mode drift,
native/HQ/evidence checks, budget preservation and crash replay. Such fixtures
do not qualify a real native observation, installed payload, live migration or
successor delivery. Report each of those boundaries separately.
