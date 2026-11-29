# Report Delivery

## Output Contract

End every explicit `$troubleshoot` invocation with one concise, user-visible
report. Lead with the result; do not make the user read the investigation
ledger to discover whether the code was fixed.

```markdown
# Troubleshooting Report

## Outcome
- Classification: DIAGNOSED-FIXED
- Confidence: High
- Fixed scope:
- Current state:

## Root Cause And Fix
- Root cause:
- Changes made:

## Verification
- Verified:
- Not verified:

## Next Action
- Owner:
- Action:
- Done when:
```

Use exactly one supported classification:

- `VERIFIED_FIXED`: complete end-to-end failure-contract proof.
- `DIAGNOSED-FIXED`: proven cause, applied owner-correct repair, and passing
  reproducer, regression, and source or affected-boundary checks for the
  named fixed scope; activation or live proof may remain under `Not verified`.
- `MITIGATED_NOT_PROVEN`: impact reduced without complete causal repair proof.
- `DIAGNOSED_NOT_FIXED`: cause diagnosed but no owner-correct repair applied.
- `BLOCKED_MISSING_EVIDENCE`: decisive evidence unavailable with no safe
  alternative.
- `UNRESOLVED`: competing hypotheses remain.

Use `High`, `Medium`, `Low`, or `Unknown` for confidence. For every next
action, name the owner, exact action, and observable done condition. If
nothing remains within a `VERIFIED_FIXED` scope, write `None within the
declared scope.` under `Not verified`.

## Blocked Handoff

Apply this contract when work remains blocked, unresolved, or needs human input,
including an SDLC coordinator's final incomplete response. Keep the four report
sections; use one compact entry per blocker rather than a raw investigation log.

- **Outcome:** Say whether the workflow is running, paused or stopped and what
  independent work can continue. Give worker activity with its observation time
  or explicitly say unobserved; an allocation or recorded claim alone is not
  live-worker proof. Report repair attempts used/allowed from the owning issue ledger,
  diagnostic observations/time separately when recorded, and the actual stop
  reason. Missing evidence with unused attempts is not budget exhaustion. If the
  ledger is unavailable, say unknown rather than inventing a count.
- **Root Cause And Fix:** Give the short sequence leading to the failure,
  expected versus actual behavior, and the exact safe error/code or failing
  assertion. Say when details were not retained or were redacted. Distinguish
  original failure, subsequent workflow repairs and remaining unknown cause.
- **Verification:** Reference the decisive evidence and explain what to review
  in it, what it proves, and what is missing. Separate original observations
  from later passing tests, simulations and counterfactuals. Follow the existing
  reference-safety rules below. For private evidence that cannot be linked, give
  a safe artifact identifier and an authorized retrieval route; do not disguise
  an outside-root path as a repository link or copy private logs into the repo.
- **Next Action:** Ask for the smallest decision-changing input. Name the owner,
  incident selector/time window, exact item to inspect, bounded retrieval steps,
  safe expected response, and how that result enables the next supported step.
  Ask a direct question when a decision is needed. Never end with only
  "provide more evidence" or "a supported resolution is required."

Complete available, authorized agent-side checks before assigning work to a
human. Reuse existing authorization; do not ask the operator to run accessible
commands, repeat searches already exhausted, renew an unused budget or approve
the same repair again. Never request secret values or raw sensitive commands in
chat; ask for protected evidence access or safe rule/error metadata instead.

If decisive evidence is irretrievable, state that explicitly. Explain whether a
supported fresh diagnostic route exists and its prerequisites. If none exists,
name the concrete policy/design decision and tradeoff for the operator, and label
it proposed rather than executable. A fresh passing trial would verify its own
scope; it would not explain the historical failure. The handoff grants no new
repair authority, acceptance waiver, budget reset or causal resolution.

Add `## Evidence Appendix` only when the user requests detail, the evidence
changes a decision, a live or production boundary needs explicit accounting,
or the remediation budget is exhausted. Keep it bounded and public-safe.
Architecture, component, timeline, layered-log, hypothesis, code-debugging,
and completion ledgers remain internal investigation evidence by default.

The optional hook records every explicit invocation in session-private
`troubleshoot-report-obligation.json` and finalizes delivery transactionally.
If the host terminates before Stop, only a resumed turn in the same session can
report that interruption. An ordinary missing,
malformed, partial, `FAIL`, or `UNKNOWN` report is advisory: Stop continues,
no tool is denied, and no generated fallback replaces the assistant response.
Prefer plain inline-code repository-relative local labels such as
`references/verification-and-reporting.md`, optionally followed by a colon and
positive line number. Inline or Markdown destinations may use relative,
platform-native absolute, home-relative, or constrained local `file:` syntax
only when their decoded canonical targets remain inside the Git repository
root derived from the event working directory; without that root, absolute,
home-relative, and local `file:` forms are unsafe. A harmless contained format
defect is advisory. Sensitive content, ambiguous or renderer-active link
syntax, an outside-root target, traversal or symlink escape, or an unsafe URI
closes as `sensitive_detected` and stops with one generic warning. The same
resolver normalizes contained targets and atomically replaces unsafe or
over-limit markup in strict exhausted-report fallbacks. Read
`references/verification-and-reporting.md` before authoring local links or
interpreting a reference warning. The hook requests no automatic replacement
report and cannot retract output already rendered by the host. Invalid trusted
coordination state, missing authority, peer Stop policy, and exact
remediation-budget exhaustion remain fail-closed.

At budget exhaustion, use the same concise report, add
`REMEDIATION_BUDGET_EXHAUSTED` and the exact stop trigger under `Outcome`,
include the bounded marker-derived blocker, blocker key, attempts, and
evidence, and use only `UNRESOLVED`, `BLOCKED_MISSING_EVIDENCE`, or
`DIAGNOSED_NOT_FIXED`. Return a hook-supplied redacted exhaustion report
verbatim. An exhausted issue remains in Unresolved-queue for final review; select
independent work without renewing its allowance. Explicit earlier user
constraints queue their actual reason without resetting issue history.

In Agentic SDLC diagnostic mode, return the required `diagnosis-v3` to
`sdlc-classify-failure`, including the result, confidence, owner handoff or
exact missing evidence, instrumentation cleanup, and return route.
