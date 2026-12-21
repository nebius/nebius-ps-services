# Factual workflow statistics

Statistics are observational. They cannot accept work, schedule workers, consume
repair allowance, authorize recovery or invalidate steering. There is no ETA or
predicted duration. Component groups do not change vertical slices or serial waves.
Implement and SDLC use one projector, journal and inventory validator. Status
reports observed running workers separately from reserved worker slots.

## Before execution

After objective intake and before SDLC first phase initialization or Implement
`prepare-specs`, the coordinator
inspects the accepted design and existing code and supplies a private architecture
inventory through the existing intake/context/design owners. Record all known
architecture even if task decomposition has not begun. Do not infer components
from task count or directory names alone. Use stable readable IDs such as
`LAYER-service` and `COMP-task-api`; retain those identities across revisions.

The private candidate uses `workflow/architecture-inventory-v1` with `layers`,
`components` and `gaps` lists. Layer rows contain `id`, `name`, `origin` and
`sources`. Component rows additionally contain `layer` and `features` (`FEAT-*`
references). Origin is `declared` for accepted planned architecture and `observed`
for existing implementation. The same ID may have one row of each origin;
conflicting names or layer assignments remain explicit disagreements. Sources are
objects with `kind`, a relative `path`, its exact `sha256` and a readable `anchor`.
Use `kind: project` for accepted design or existing code in the registered
checkout. Before project documents exist, declared architecture may cite
`kind: objective` with the current accepted `objectives/rNNNN.json` snapshot
path from `objective.json`. This exposes only its reference and digest, never
the private snapshot content. An objective alone cannot prove existing code.
Use public-safe names and anchors; never include URLs, credentials or raw source.
Record unresolved architecture and unplanned scope in `gaps`.

Invoke the private owner using the bound native identity:

```bash
python3 <skills-root>/worktree/scripts/workflow_statistics.py inventory \
  --run-dir <bound-run> --candidate <private-inventory.json>
```

This validates exact source bytes in the registered checkout or accepted objective. It creates
an immutable initial report before phase execution. Refresh the inventory through
the same command after context/design or observed code changes; earlier snapshots
remain immutable. Missing facts remain unavailable, never an invented empty
architecture. An initializer without inventory reports that gap explicitly.
Refresh the inventory's gap statements after plan acceptance or revision and
recovery when earlier uncertainty has been resolved. Preserve source-bound
architecture facts; remove only gaps contradicted by newly observed owner facts.
The projector does not reinterpret free-text gaps as current evidence.

## During execution

Locked tasks add `Name`, `Primary component` and `Touched components` fields.
Primary component uses one inventory `COMP-*` reference or explicit `unknown`;
touched components are additional references or `none`. Count each
execution/task identity once by its primary component. Show known totals alongside
undecomposed slices and unassigned tasks. Planning eligibility is distinct from
observed worker overlap.

Planned and prepared task definitions use the execution owner's canonical
fingerprint. Preparing an unchanged locked plan does not create task scope
changes or rewrite the initial baseline.

After publishing each coherent checkpoint and current state, including plan
acceptance/revision, blocking, recovery and terminal outcomes, call:

```bash
python3 <skills-root>/worktree/scripts/workflow_statistics.py checkpoint \
  --run-dir <bound-run>
```

Intake and execution owners also record successful transitions automatically.
Existing pause/resume adapters record explicit pauses. `SDLC_STATISTICS` or `IMPLEMENT_STATISTICS` output
contains a deduplicated summary ID and saved report reference. Show each new
summary in chat once, including checkpoint command results; repeated observations
do not create history. If reporting returns unavailable, report that measurement
gap and continue the owning workflow. Do not route it to product repair control.

### Concise SDLC milestone updates

Automatic SDLC notifications include `progress` when their semantic presentation
changes. Show its summary, `observed_at`, compact `tree`, legend and next boundary
after coherent delivery, phase, wave, worker claim/terminal, blocker or recovery
transitions. Include `milestone` when present: it names newly recorded deliveries
without labelling historical deliveries as new on first adoption. Coalesce rapid
transitions into the latest coherent update. Remember
the presentation ID in ordinary conversation state; `presentation_changed: false`
does not need another chat update. Heartbeat timestamps alone do not change that
ID. Explicit status requests still receive the current timestamped view. In a
terminal use the returned ASCII `tree` in a `text` fence. Graphical clients may use
the returned `diagram` in a Mermaid fence. Both contain the same bounded nodes,
ownership and dependencies; text puts dependency names beside their consumer.

The diagram begins with HQ's user-facing supervision and the bound coordinator.
It shows the current execution frontier, actual wave/task membership, dependency
edges and workflow claims. Solid links mean ownership or a claim; dotted links
mean dependencies or sequential waves. Sibling planned tasks do not prove parallel
execution. Multiple claims are labelled concurrent workflow claims, not measured
native process overlap. Worker nodes include their attempt and last reported phase;
the full structured view includes heartbeat age. Native liveness remains
unobserved unless the coordinator separately obtains a fresh authenticated native
observation. Label that count with its own time and never merge stale observations.

Task acceptance, integration, promotion and recorded slice delivery are distinct.
Progress checks local producer/completion/coordinator bindings or remote result
record bindings; it does not rerun historical qualification or grant delivery
authority. Inconsistent records produce an explicit count gap. No accepted program
means an unknown total. Deferred and terminal allocations do not become live
workers. HQ/coordinator/idle metadata sessions are not implementation workers.

Purpose excerpts use bounded, screened words from existing task names. Slice
`scope` is derived from its member tasks, not an independent title. Waves show
batch size; the child task descriptions supply their scope without duplication.
Missing or unsafe descriptions say `purpose unavailable`. No model call or extra
repository read is needed. These excerpts are labels, never executable instructions.

At most four tasks, 16 nodes and 18 edges appear; the graph runs top to bottom.
The footer separates hidden `history` (done/superseded waves), other `deferred`
details, and records hidden by the display `limit`. Dependency links not drawn
are counted separately. These are hidden records in unfinished slices, not work
completed, work remaining, or the full program total. Delivered slices are
represented by the separate delivery counter; undecomposed slices have no task
or wave records to count. The same report's `detail_counts` reconciles shown plus
hidden records with its frontier totals, including retained retired task records.
Full structured facts remain available. Labels do not consume native handles or
arbitrary goal bodies. Full task names are screened before truncation; paths,
URLs, markup and recognized sensitive patterns are rejected. State is explicit
text. Mermaid uses plain rectangles and supported arrows only: no class
annotations, CSS, custom
shapes or client styling. Labels wrap at 26 ASCII columns using supported `br`
breaks, within the terminal's 40-column label limit. The ASCII tree is at most
78 columns wide and avoids the terminal Mermaid renderer's tall boxed layout.
The profile is qualified against the official Codex 0.172 renderer at 80 and 120
columns; narrower or other clients should use the ASCII tree. See the
[terminal renderer contract](https://github.com/openai/codex/blob/rust-v0.172.0/codex-rs/mermaid/README.md).
Phase labels include documented output checkpoints (`plan_locked`,
`execution_prepared`, `tests_red`, `tests_ready`) and diagnosis (`troubleshoot`),
as well as active skills. Unknown phase strings stay unknown; they are never
rendered as arbitrary labels or interpreted as run completion.
Execution labels also cover specification preparation, TDD sealing, pending
revisions, repair, sealing, promotion and cleanup. These are observed milestones;
none implies a running worker or a verified delivery. Unrecognized states remain
unknown instead of rendering arbitrary text.
`progress.text` combines summary, next boundary and the same tree. The suggested
next boundary is descriptive; only existing owners decide eligibility or launch.

This is one presentation of the existing statistics snapshot, journal and
notification path. It creates no scheduler, polling loop, agent, new state owner
or additional reporting journal. Reporting failure remains advisory. Historical
observations without this view retain their original representation.

## Reports and status

Private `statistics/` contains immutable revision-bound `events/`, source-bound
`inventories/`, `initial.json`/`initial.md`, replaceable `current.json`/`current.md`,
immutable `terminal/` reports, and deduplicated `notifications/`. These files are
outside decision evidence and plan fingerprint inputs. Initializer admission is
limited to this recognized safe storage shape and pre-execution observations.

Standalone Implement uses `$implement progress-report [project-folder]` for
development progress and `$implement status [project-folder]` for local delivery.
The historical scheduler used the following statistics projection.
It acquires an existing read lock without creating files and reports
unavailable on contention or incomplete checkpoint publication. It never advances
execution or refreshes reports. Submission, independent acceptance, integration,
promotion and cleanup are separate outcomes.
Canonical worker-result receipts distinguish submitted and blocked results from
running work, acceptance and integration. Observation follows the typed current
assignment selector, including published helper and baseline revisions. A pending
revision retains the original blocked attempt's provenance; a recovered attempt
uses its selected assignment. Missing or invalid selected lineage makes the
report unavailable. A terminated worker may still reserve a
scheduler slot until its owner reconciles it; reserved slots are not live workers.
Summaries show current and retired task counts, accepted results before retirement,
and the unique logical task total across both. A replacement task with the same
identity counts once in that total; its retired result never accepts the replacement.
Counted repair dispatches come from the repair owner's immutable receipts and
remain separate from successful worker transfers and measured recovery operations.
Reports observe these records without changing their budgets or authority.
Current repair observations require the adopted issue policy: no feature-wide
dispatch limit, ten attempts per distinct issue within each feature, and an exact
match between the factual dispatch count and immutable receipts. Historical
observations remain unchanged; malformed counts or retired active limits remain
unavailable instead of being converted by the reporter.

Timing uses monotonic nanoseconds with opaque machine/boot/clock provenance and
UTC timestamps for presentation. Process-only fallback cannot bridge restarts;
reboot or missing boundaries produces gaps. Report whole-workflow elapsed,
per-phase/per-attempt intervals, pauses, accumulated task time, interval union
and observed overlap separately. These are elapsed observations, not CPU usage
or productive effort. Inclusive stage counters are supplemental. Interrupted,
blocked and failed runs remain explicitly partial. Task completion is not a
percentage of elapsed time.

Peak observed worker count is the maximum running count across preserved coherent
owner states and the current snapshot. It remains available when incompatible
clocks prevent measuring overlap duration. Reserved, blocked and submitted tasks
do not count as running workers. A zero-duration point sample does not supply
missing elapsed intervals; duration totals remain unavailable if only such samples
are measurable and other intervals are missing. Fully measured zero-length
attempts still have a known zero duration.

Ordinary checkout cleanup retains private reports. The disposable verifier
archives sanitized statistics before removing its owned native homes. Preserved
reports and failed/interrupted trial outcomes are never converted to current proof.

Clock semantics: [Python 3.12 monotonic clocks](https://docs.python.org/3.12/library/time.html#time.monotonic).

## Implement and transition overhead

Implement phases come from specification bootstrap, execution, wave validation,
promotion and automatic delivery receipts. Its completeness concerns the accepted
objective, not the entire application; scope remains unplanned until plan acceptance.
Corrections retain earlier executions and follow the current corrective execution.
Integrated tasks do not prove aggregation or cleanup. Missing boundaries remain
unavailable, and late inventory cannot manufacture the original initial report.
Ownerless or mixed-owner observation history is unsupported and returns unavailable;
restore a matching quiescent bundle instead of converting retained history.

Heartbeats preserve liveness updates without full reporting scans. Refill records
one completed transition while distinct launch, result, acceptance, recovery and
delivery events remain separate. Basis reuse is confined to the same protected
transition; later transitions reverify all inputs. Recheck after external validation
or relevant mutation. Retain full history checks; no persistent validation cache.

Benchmark frozen working-byte versions with identical repeated fixtures. Separate
added reporting cost from optimization gains and instrumented cost attribution from
unprofiled latency. Never infer a speedup from fewer function calls alone.

## Attributed owner timing

`workflow/timing-v2` batches preparation, admission, launch, validation, repair,
integration, cleanup, observed tools and coordination-wait counters per owner
transition. Lock measurements cover acquisition only. First/last clock stamps
bound observations; each measured duration requires comparable monotonic clocks.
Unknown samples are counted explicitly. These inclusive totals can overlap and
must never be added to infer whole-workflow elapsed time. Unobserved native tools
remain unknown; verifier receipts own preflight collection, queue and execution
timings. Telemetry errors cannot change product results or recovery authority.

Execution Git commands, including commit hooks and byte-exact seal-message
plumbing, use the shared bounded process owner without a duration deadline.
Ordinary hook descendants must be quiescent before returning or initiating Git
recovery. Tool counters include these observed execution commands.
