# Code Review

## Using this skill

From the task worktree, run `$code-review` and identify the diff or base branch. Address
required findings and repeat the affected checks before opening the PR.

`code-review` is a neutral, evidence-based review skill for the current local
branch, local diff, changed files, modules, repository areas, or provided
patches. It focuses on bugs, regressions, test gaps, reliability risks,
security-adjacent issues, maintainability, abstraction quality, modularity,
type boundaries, file-size growth, spaghetti branches, and missed
simplifications.

Every run is findings-first. A direct standalone `$code-review` invocation
then fixes only safe in-scope findings, validates each fix with focused
repository-native red-before/green-after proof, reviews its touched diff, and
returns the complete prioritized ledger. An already-green or unrelated check
cannot authorize a fix. All modes use no-write/no-cache validation settings
where available and remove exact task-created artifacts before reporting.
Implicit selection, nested workflow use, and explicit no-write requests such as
review-only, audit-only, or report-only stay non-mutating and preserve the original
index and worktree, including concurrent edits. Priority and auto-fix safety
remain independent.

Validation establishes exit semantics before running a check. Untracked files
use existing file linters or a separate disposable Git copy for whitespace
checks; the reviewed index stays unchanged. Do not combine Git's `--no-index`
and `--check` options or suppress unexpected failures.

## How review works

Start with the accepted problem, expected result and behavior that must stay
unchanged. Tie every check to the code it actually inspected or ran. A passing
checkout test cannot clear a different staged version.

```mermaid
flowchart TD
    A[Identify changed implementation] --> B[Identify affected interfaces]
    B --> C[Find callers including unchanged projects]
    C --> D[Trace downstream dependencies]
    D --> E[Check existing consumers and stored data]
    E --> F[Evaluate failure and recovery paths]
    F --> G[Verify real interactions and regression tests]
    G --> H[Determine actual impact and coverage gaps]
```

For example, a caller might pass a raw client to a verifier that needs a
services object. Mocking the verifier hides the failure. Exercise both together
and substitute the transport instead. If the index is broken and the checkout
is corrected, identify the staged regression. In the reverse case, keep the
checkout problem outside the staged verdict.

## Who owns the next step

```mermaid
flowchart TD
    A[Implementation workflow] --> R[code-review]
    B[create-pr] --> R
    C[review-pr] --> R
    D[align] --> R
    R --> E[Understand intent and freeze scope]
    E --> F[Analyze implementation and impact]
    F --> G{Significant decision or technical uncertainty?}
    G -->|Yes| H[Use read-only research within scope]
    G -->|No| I[Validate and challenge findings]
    H --> I
    I --> J{Architecture change required?}
    J -->|Yes| K[Recommend design assessment and gate the change]
    J -->|No| L[Classify findings]
    K --> L
    L --> M[Return findings and validation evidence to the parent]
```

The diagram shows nested review. The parent retains its authority and decides
what follows. Direct reviews apply the same evidence checks before any safe
repair. `research` investigates significant decisions with permitted sources.
If a decision depends on missing evidence, explain what would resolve it.
`design` owns architectural alternatives, `apply-security` owns dedicated
security assessment and `align` coordinates cross-project consistency.
`create-pr` owns preparation and publication, `review-pr` owns contributor
feedback and readiness, and `merge-pr` owns protected merging.

## Reading a finding

An illustrative report for a staged change might read as follows.

> **CR-001 · P1 High · Blocking · High confidence · Introduced**
>
> **Caller passes the wrong object** (`caller.py:5`). Verification must return
> readiness. The caller passes `services.client`, so the verifier's access to
> `services.client` fails before it can check readiness. No guard adapts it.
> The mock bypasses this access.
>
> **Evidence** — For the unchanged input `"candidate"`, real verification
> passes on base B, fails on staged S and passes on checkout W. The mock
> passes on S and W. Trimming padded keys is a separate acceptance check.
>
> **Correction** — Pass the services object as on B. A second accepted type
> would expand the verifier contract. Rerun the real positive and negative paths
> on the corrected index.
>
> **Auto-fix: Gated** — W already differs from S. **Disposition: Deferred**.

In a real report, define B, S and W with the commit ID or manifest digests
and identify the exact command and inputs for each result.

## Files

- `SKILL.md`: runtime review contract, workflow, guardrails, and output shape.
- `agents/openai.yaml`: UI metadata and implicit invocation policy.
- `references/quality-rubric.md`: neutral review rubric, severity model,
  blocking conditions, focused-fix validation, strict implementation-quality
  standards, and approval bar.
- `evals/trigger-prompts.csv`: canonical should-trigger and should-not-trigger examples.
- [Quality cases](evals/evals.json) and [scoring guide](evals/process-cases.md)
  for staged snapshots, interface errors, false alarms, recovery and remediation.
- `evals/score.py` summarizes independently graded trials. The real Git
  controls and scoring tests run with
  `python3 -B -m unittest discover -s code-review/scripts` from the catalog.
- `scripts/test_code_review_contract.py`: deterministic contract checks for
  invocation modes, remediation safety, focused validation, reporting, and
  isolated installation.

## Boundaries

- Use `code-review` for neutral findings-first review of local code changes,
  modules, repository areas, or provided patches.
- Use `review-pr` for GitHub PR review by number, URL, or current branch,
  branch updates, conflict repair, checks, reviews, and merge readiness.
- Use `align` for project-wide repair across code, tests, docs, CLI, workflows,
  and configuration. It is an explicit outer workflow: `code-review` itself
  never resolves, loads, or invokes it, while the caller remains responsible
  for any separate repository policy requiring a post-change alignment pass.
- Treat focused fix proof as narrower than project alignment. A direct review
  reruns the finding-specific proof and available scoped tests and static
  checks. Match whitespace checks to the reviewed snapshot. Use
  `git diff --check` for unstaged tracked changes. Outside Git, compare the
  original and repaired files and run scoped file checks. Review the final
  changes for regressions.
- Keep all nested lanes report-only. create-pr delegates the complete frozen
  candidate before publication; review-pr delegates PR diff analysis while
  retaining GitHub state, repairs and readiness. align retains remediation
  ownership for its changed-scope lane.
- Use `system-design-rules` for design-phase architecture decisions before
  implementation.
- Use `apply-security` for security-specific scans, threat modeling, and
  remediation.
