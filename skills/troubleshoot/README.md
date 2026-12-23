# Troubleshoot Skill

## Using this skill

From the checkout or target where the failure can be investigated, run `$troubleshoot`
with the failing command and observed result. Repeat the original operation to verify
the repair at its causal owner.

`troubleshoot` is a causal-investigation and repair skill for difficult software
and infrastructure failures. It is implicitly invokable, but its activation
does not expand the authority of the surrounding task.

## Core Model

```text
INTAKE -> DISCOVERY -> BASELINE -> MODEL -> HYPOTHESES -> EXPERIMENTS
       -> LOCALIZED -> PROVEN -> REMEDIATED -> VERIFIED -> REPORTED
```

Seven operational phases group these unchanged states: define/classify, baseline,
map/prioritize, investigate/narrow, establish causality, repair the owner, then
verify/report. Initial routing is code, infrastructure, mixed or undetermined;
configuration, compatibility, permissions and resources are cross-cutting causes.
The [triage guide](references/triage-and-routing.md) selects the starting boundary.

Use one coordinator and [conditional parallel investigation](references/parallel-investigation.md)
only for independent evidence questions. Normally two native read-only investigators
(maximum three) share the task budget, with five-minute deadlines shortened by
remaining time. Host authorization and enforceable passive access are prerequisites;
otherwise continue serially. The coordinator owns active diagnostics, causal
conclusions and remediation; cancel unnecessary work and reconcile all outcomes.
These limits are evaluation defaults, not demonstrated performance optima.

The workflow preserves evidence before functional edits, maintains competing
hypotheses, chooses discriminating experiments, localizes the earliest
divergence, and requires a causal mechanism before claiming root cause.
Discovery starts with the implicated component, effective configuration and immediate
dependencies. Expand only when evidence crosses a boundary, contradicts the model,
reveals an unknown dependency or fails to explain intermittency. Verify versions
when a command or interpretation depends on them.

Every consequential command tests a stated hypothesis with expected supporting
and falsifying evidence, a timeout or output bound, and a defined next branch.
The workflow prohibits indefinite tails, arbitrary sleeps, passive terminal
waiting, and broad unfiltered log dumps.

## Decision Approach

Technical route, decision approach and urgency remain independent. Use a familiar
pattern to prioritize a candidate and a check that can disprove it; analyze a
predictable mechanism; use bounded experiments for uncertain interactions; orient
with discriminating evidence when the context is insufficient. Reclassify when
evidence changes, retaining budgets/history and reopening invalidated exclusions.

Cynefin, recognition-primed decision making and bounded rationality motivate this
lightweight policy within the existing loop. They do not prove model expertise,
permit emergency mutations or replace baseline, alternatives, counterfactual proof,
owner repair and independent verification. Time reserved for verification is
planning guidance, not a new early-stop gate. The [joint qualification plan](../design/evals/refactor-qualification.md)
compares original, editorial-only and framework candidates before installation.

## Evidence-Gated Completion

Troubleshooting records examined boundaries and material unexamined boundaries with
reasons, target identity and incident window. Unexamined stays unknown; there is no
mandatory global inventory or fixed eight-row log ledger. Keep negative evidence,
contradictions, query failures, truncation, stale sources and clock uncertainty.
Every material hypothesis records support, contradiction, prediction, falsifier
and status. Exclusions bind target, path, configuration and window; contradictory
evidence reopens them. Invalidate affected evidence after deployment, restart,
configuration or topology changes. After three consecutive completed observations that neither distinguish
hypotheses nor narrow a boundary, rebuild the model without extending any budget.
Primary local logs do not require remote provider admission.

The user-visible report is a concise projection: outcome, root cause and fix,
verification and unverified scope, then an exact owner/action/done-when next
step. `FAIL` and `UNKNOWN` remain internal evidence states; they do not stop the
agent while another safe bounded result can change the decision. Detailed
matrices and ledgers appear only in an optional evidence appendix.

A [blocked handoff](references/report-delivery.md#blocked-handoff) states whether
work is running or stopped, the failure steps and safe exact error, evidence to
review and missing details, actual repair attempts used/allowed, and any needed
operator action or question. Missing evidence can stop work before the repair ceiling;
diagnostic effort is reported separately. Irretrievable evidence requires an
explicit supported next route or a clearly labeled policy decision, never a
vague request for logs, a speculative retry or an implied acceptance waiver.

`DIAGNOSED-FIXED` means the cause and owner are proven, the owner-correct repair
is applied, and the reproducer, focused regression, and source or affected
boundary pass for the fixed scope. Installation or live replay may remain
explicitly unverified. `VERIFIED_FIXED` remains complete end-to-end proof;
`DIAGNOSED_NOT_FIXED` means no owner-correct repair was applied.

## Design Handoff

`troubleshoot` does not invoke `design` for ordinary system modeling,
hypothesis work, or a localized invariant-restoring repair. After the cause is
proven, it routes a durable remediation through `design` before implementation
only when the change affects architecture topology, component or service
responsibilities or boundaries, a public interface, data ownership or
lifecycle, a migration, or a cross-component workflow. Implementation size,
algorithmic complexity, concurrency difficulty, or a large rewrite inside one
existing private boundary does not make a repair design-scale.

The handoff supplies the proven causal chain, violated invariant, requirements,
constraints, non-goals, fixed technologies, and regression oracle. `design`
owns the solution design and `/plan` handoff; `troubleshoot` retains causal
proof, post-implementation verification, and final reporting. In the archived
Agentic SDLC integration, the causal handoff went first to
`sdlc-classify-failure`, which records
the failure class, retry state, and `next_recommended_skill`; the coordinator
then routes to the recorded design, plan, or other owning phase.

## Historical Agentic SDLC Diagnostic Mode

This section documents archived integration contracts. The SDLC classifier and
coordinator skills are unavailable in the current catalog; these are not current
invocation instructions.

`troubleshoot` is absent from the happy path. Every distinct coordinator, wave
or task issue receives bounded skill triage. An already proven mechanical cause
can return to its existing classifier route. Ambiguous, persistent, intermittent
or cross-boundary failures enter the full diagnostic branch. The
diagnostic session for prepared execution stays in the registered private
integration worktree. Before preparation, it inspects only the phase-owned
candidate evidence and read-only accepted context without inventing a plan or
integration checkout. It preserves the exact failed commit and criteria and may
use only reversible,
uncommitted instrumentation that is removed before handoff.

It does not commit a product fix or call design, planning, or implementation.
It returns one structured `diagnosis-v3` to `sdlc-classify-failure`, including
the earliest divergence, violated invariant, causal chain, counterfactual,
alternatives eliminated, confidence, regression oracle, evidence references,
and the bounded owner handoff. Missing evidence and competing hypotheses stop;
failure to find an implementation bug does not authorize redesign.

The `validation_defect` result supports diagnosis after a failed counted
mechanical repair. Complete causal proof, bounded repair scope, affected files
and the original regression check are required. Classification and the next
counted dispatch remain with their existing owner; this diagnostic branch does
not repair the candidate or reset counters. Retired active diagnosis records are
rejected without conversion.

Use `plan_defect` for a proven frozen-command error. Preserve the original
producer failure, demonstrate the command-only counterfactual, and return the
bounded diagnosis to classification. Plan review and counted corrective
execution remain with the workflow owners.

Each distinct issue within a feature receives ten repair attempts across all
owners and sessions, with no implicit time deadline. Standalone issue history
persists privately across marker replacement; the tenth failed repair enters
Unresolved-queue. Select independent work and perform unresolved review at the
end. A fresh session or routine continuation does not renew exhausted attempts.
Nested SDLC Troubleshoot uses the classifier's existing allowance and queue.
See [the shared continuation policy](references/continuation-policy.md).

Optional numeric session-profile flags remain explicit user constraints, up to
ten attempts and 180 active minutes. Existing numeric deadlines remain binding;
a bare invocation retains its profile. New decision-changing evidence and a
falsifiable hypothesis are required before every repair. Diagnostic observation
and causal-model reassessment do not consume another repair allowance. Explicit
earlier limits queue the actual exhausted issue and preserve their constraints.

Every counted attempt records the exact marker blocker key. A missing, mixed,
or carried binding makes the marker invalid and enters repair instead of
exhausting the new blocker. Marker validation and repair consume no attempt.
Pending authorization feedback retains the precise marker or transition error
and gives complete canonical repair guidance. While a budget transition is
pending, the only admitted tool is one exact `apply_patch` targeting the
advertised `current.md`: use `*** Update File` when it exists or `*** Add File`
only when it is absent. `*** Delete File`, delete/add replacement, shell
rewrites, and other tools remain denied. A resolved marker is completed evidence, not an
exhaustion lock: a later bare invocation keeps the saved profile and admits
discovery without pending marker replacement. Explicit profile flags preserve
the resolved marker core through the profile-only handshake. Fresh-state
guidance calls its source the prior terminal marker only after exhaustion.
Invalid active-resize markers
must restore their exact pre-resize non-profile state; deleted resize markers
fail closed and require the exact prior marker or a fresh user-authorized
session rather than a budget reset.

Every explicit `$troubleshoot` invocation also creates a terminal report duty
in session-private `troubleshoot-report-obligation.json`, even when no
remediation marker exists. Success, blocking, tool or coordination error,
ordinary stop, unresolved work, and exhaustion all use the same concise report.
An ordinary incomplete or malformed report records `advisory_incomplete` and
continues; it does not request another turn, deny tools, or emit a generated
fallback. Prefer repository-relative inline labels, but inline or Markdown
local targets may use repository-relative, native absolute, home-relative, or
strict local `file:` syntax when canonical resolution keeps them inside the
full Git repository root derived from the event working directory. Without a
proven Git root, absolute, home-relative, and local `file:` forms remain unsafe.
This allows sibling-project evidence while rejecting outside-root, symlink
escape, and ambiguous or renderer-active link syntax. A contained format defect
is advisory; sensitive content or an unsafe target records
`sensitive_detected`, stops with one generic warning, and requests no automatic
replacement report. Stop is terminal detection, not retroactive redaction of
output already rendered by the host. Exhaustion remains strict, never truncates
reference markup, and preserves public-safe marker-derived blocker and attempt
evidence in the same concise envelope. A host process that dies before Stop can
only be reported after same-session resume.

For incidents, stabilization and diagnosis remain separate. A restart,
rollback, failover, retry, cache clear, or scale change can mitigate impact but
does not prove why the failure occurred.

## Live Product Validation

Live verification separates causal ownership, target recovery state, and proof
lineage. Each trial freezes its declared product workflow; changing that
declaration starts a new lineage and cannot clean earlier evidence. Codex may
operate the declared workflow and perform authorized stabilization or recovery,
but an out-of-band mutation that performs, bypasses, or pre-satisfies a
product-owned step marks the affected evidence intervened. Nominally read-only
observation is also classified by effect when it can alter criterion-relevant
state or execution. After owner-correct repair, verification resumes from a
declared or independently proven known-good product-supported checkpoint before
the earliest product divergence or contamination, proves earlier writers are
quiescent, observes the product perform the relevant transition, and checks
authoritative postconditions independently. A healthy target or successful
no-op after manual pre-satisfaction is mitigation, not proof.

## Observability Evidence

Runtime observability is a gated experiment, not a default first step. After
building the system model and hypotheses, `troubleshoot` uses
`$nebius-grafana-query` in evidence-provider mode only when scoped telemetry can
change the investigation decision and non-Grafana evidence shows that one
matching metric, log, trace, platform, or change signal is expected to exist for
the deployed target. A symptom or generic datasource possibility is not enough.
Deterministic local failures, already conclusive evidence, unproven signal fit,
missing authority, unresolved deployed selectors, and unbounded time windows
make the path ineligible with zero Grafana calls.

Only after those gates pass does the provider perform one lazy datasource
readiness check per investigation. Troubleshooting starts with one cheapest
query for the single matching signal; the cumulative six-query fast and
four-query deep allowances are ceilings, not targets. Each additional query
must answer a newly recorded decision-changing question, and a missing signal
does not trigger broad telemetry-family fan-out. Total and per-stage remaining
budgets round-trip with every response, including verification.
`troubleshoot` interprets the returned structured facts and retains
causal-proof ownership. Correlation never becomes root cause by itself. Passive
production telemetry remains read-only and does not authorize remediation.

When Grafana connectivity is unavailable, the investigation does not install,
repair, or repeatedly check it. Optional telemetry is skipped; decisive missing
runtime evidence produces `BLOCKED_MISSING_EVIDENCE` with the exact data gap.

## Repair Boundary

- Code and tests may be repaired when the surrounding request asks to solve the
  problem and does not prohibit changes.
- Confirmed non-production systems may receive bounded, reversible live changes
  with an identified target, dry run where available, and rollback path.
- Production and unconfirmed targets remain read-only until the user authorizes
  the exact live action.
- An authorized task includes creating new credentials and secrets necessary
  for its identified target and intended access scope; do not request separate
  approval solely for that creation. Store values only in the intended secret
  store or protected runtime file, never in chat, logs, Git, documentation, task
  state, or other artifacts. Reuse authorization already given. Destructive or
  irreversible actions, replacement or revocation of existing credentials, IAM
  access expansion, unrelated data changes, public exposure, deletion, or material
  availability or cost impact require action-specific approval only when not
  already covered by the user's authorization.

## Progressive Disclosure

- `SKILL.md` owns the universal state machine, authority model, conditional
  design-routing gate, anti-thrashing gates, completion criteria, and output
  contract.
- `references/investigation-protocol.md` owns detailed evidence and proof rules.
- `references/software-failure-playbooks.md` owns code and shell failure classes.
- `references/infrastructure-failure-playbooks.md` owns installed and distributed
  stack failure classes.
- Technology-specific procedures live in `references/slurm.md`,
  `references/soperator.md`, `references/kubernetes.md`,
  `references/nebius.md`, `references/linux.md`, `references/network.md`,
  `references/storage.md`, `references/gpu.md`, and
  `references/code-debugging.md` and are loaded only after stack discovery.
- `references/live-product-validation.md` owns product-versus-intervention
  boundaries, evidence lineage, owner-correct repair, clean replay, and
  claim-scope rules for live product testing.
- `references/technique-selection.md` maps causal questions to diagnostics.
- `references/verification-and-reporting.md` owns closure and reporting.
- `references/observability-evidence.md` owns the runtime-evidence eligibility,
  scope, staged-query, and unavailable/partial contract.
- `references/remediation-budget.md` owns attempt identity, limits, durable
  marker state, continuation tranches, and exhaustion reporting.
- `assets/hooks/` contains the optional `UserPromptSubmit`, `PreToolUse`, and
  `Stop` guard bundle.
- `scripts/` contains deterministic evidence helpers and their tests.
- `evals/` contains trigger and process evaluation cases.

## Helper Commands

```bash
python3 troubleshoot/scripts/collect_evidence.py \
  --root . \
  --output /tmp/evidence.json

python3 troubleshoot/scripts/repeat_command.py \
  --runs 50 --timeout 120 --out /tmp/runs.json -- command arg

python3 troubleshoot/scripts/compare_evidence.py \
  /tmp/good.json /tmp/bad.json \
  --ignore /collected_at \
  --max-differences 1000 \
  --out /tmp/diff.json
```

The collector and comparator are read-only toward inspected state. The repeated
runner executes the exact supplied argv without a shell and inherits that
command's side effects, so use only a safe, authorized, idempotent reproducer.
Do not pass secrets in argv. Redaction is best-effort: treat output artifacts as
sensitive and review them before sharing or committing. Runner exit `0` means
measurement completed; inspect `pass_count` and `pass_rate` for command results.
Exit `2` means a helper or launch error and `130` means interruption.
The collector also exits `2` when any requested observation is unavailable,
failed, skipped or truncated, retaining the available partial evidence.
Truncated runner streams have empty tails: a discarded prefix can contain the
label needed to recognize a credential. Byte counts and truncation flags remain;
signatures cannot distinguish contents withheld this way. Comparison output
redacts nested keys as well as values and disambiguates colliding display labels.
Comparison paths use JSON Pointer, including the empty string for the document
root. The comparator counts all differences but retains only the requested
bounded number and reports whether the list was truncated.

## Validation

```bash
python3 \
  /Users/example/.codex/skills/.system/skill-creator/scripts/quick_validate.py \
  troubleshoot
PYTHONDONTWRITEBYTECODE=1 \
  python3 align-skill/scripts/validate-skill-structure.py \
  --profile stateful-workflow troubleshoot
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s troubleshoot/scripts \
  -p 'test_*.py'
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s troubleshoot/assets/hooks/tests \
  -p 'test_*.py'
```

Static metadata validation establishes trigger readiness, not observed runtime
activation. Use fresh Codex sessions for positive and negative trigger checks.

## Important Files

- `SKILL.md`: runtime contract.
- `agents/openai.yaml`: UI metadata and implicit invocation policy.
- `references/`: detailed investigation guidance.
- `assets/hooks/`: optional local remediation-budget enforcement.
- `scripts/`: deterministic evidence utilities and tests.
- `evals/`: trigger and process evaluation material.

## Adaptive Refactor Qualification

The core guide keeps detailed design handoffs, marker lifecycle and report
delivery in explicit conditional references;
provider admission remains in the observability adapter. Hook state schemas,
public budget flags, report classes, shared Stop arbitration and trusted-loader
ownership are unchanged. Hooks do not prove semantic causality or novelty.

See [helper contracts](references/helper-contracts.md) for selective collection
and schema-v2 trial counts. See [diagnostic benchmark](evals/diagnostic/README.md)
for isolated fixtures, paired runs, hidden oracles, measurements and promotion.
Static tests do not establish model diagnostic accuracy or live provider coverage.
Actual installation and runtime activation remain a separate rollout. Rollback
restores the prior reviewed payload, never a parallel legacy mode.

## Layered Qualification

The original twelve cases and platform replays remain intact. Structured quality
cases and process scenarios add route changes, shared symptoms, conditional
parallelism, worker evidence conflicts, scope violations, cancellation, vendor
proof limits and correct abstention. Guides share applicability, version
fingerprint, distinguishing evidence, interpretation, next branch, effects and
verification; AMD and provider routing supplement the existing overlays.

The [diagnostic evaluator](evals/diagnostic/README.md) counts parent/worker actions
and usage once, reports coordination overhead, and rejects incomplete accounting.
Qualification targets include no accuracy regression, 20% fewer aggregate diagnostic
actions on successful core pairs, 20% lower elapsed time on predeclared successful
parallel pairs, no overall median latency increase and at most 25% aggregate token
growth on parallel pairs. These are targets, not measured gains. Native descendant
coverage and installed command support need independent qualification.
