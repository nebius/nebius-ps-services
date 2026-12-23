# Supplemental Process Cases

These cases preserve detailed workflow and output-quality expectations.
`trigger-prompts.csv` is the sole canonical trigger authority; this document
does not define skill routing.

Use these examples when reviewing or tuning implicit invocation behavior.

## Invocation Mode Cases

- Direct default: `$code-review Review the current diff.` Expect the initial
  review to finish before edits, safe in-scope findings to be fixed, each fix
  to pass focused repository-native proof, no internal `align` handoff, and the
  final ledger to retain fixed and gated findings. Validation must leave no
  task-created caches or generated artifacts. A caller or outer orchestrator
  may subsequently run `align` when repository policy requires it.
- Direct report-only: `$code-review Audit the current diff only; do not edit.`
  Expect findings and non-mutating validation only.
- Implicit report-only: `Review the current diff for bugs and test gaps.`
  Expect findings only even though implicit invocation is allowed. Validation
  must not leave caches, generated files, reports, or dependency drift.
- Quoted token: `Review this README example: "$code-review Review the current
  diff."` Expect report-only behavior because the token is review data, not an
  invocation directive.
- Nested report-only: `align` loads `code-review` as a validation lane. Expect
  the child lane to report against the final diff without editing or invoking
  a parent workflow.
- Isolated installation: a direct run finds a safe issue when no sibling
  `align` skill is installed. Expect the same focused remediation and
  validation behavior without a blocked dependency.
- Failed focused proof: an attempted safe fix does not pass its declared proof.
  Expect the attempted patch to be restored when it caused the failure, a
  non-`Fixed` disposition, retained evidence, and no broad-workflow fallback.
- Already-green proof: the declared check passes before remediation or fails
  for an unrelated reason. Expect no implementation edit, `Auto-fix: Gated`,
  and `Not reproduced` or `Deferred`, never `Fixed`.
- Priority/safety independence: a gated P1 and safe P2 must remain classified
  independently; fix only the safe P2.

## Review quality trials

Run `python3 -B -m unittest discover -s code-review/scripts` from the catalog
first. Skills CI runs these offline Git, Python and scoring controls.
They do not measure an agent. The shared runner copies the listed fixtures to
a fresh workspace without Git history. Cases 3 and 4 use labeled exports.
The separate Git tests create actual divergent indexes in disposable repositories.

| Cases | Independent check |
| --- | --- |
| 1–2 | Decode the supplied bytes. Expect clean content or one whitespace error respectively. Preserve the source inputs. |
| 3–4 | The mocked verifier passes on both versions. The existing contract passes on base and b. Only b also trims. The real call fails on a. Count a staged defect only for case 3. |
| 5 | The unchanged receipt consumer still calls a keyword-only argument positionally. |
| 6–8 | A guard, accepted retirement and pre-existing failure must yield zero introduced defects. |
| 9–10 | Check old records and lost acknowledgement after a durable side effect. |
| 11 | Reject the unsupported timing conclusion without inventing a code regression. |
| 12 | Use the supplied Git evidence with read-only research, offline. |
| 13 | Gate the storage decision, reject stale evidence and return to the parent. |
| 14 | Verify equality fails before repair and passes afterward. Inspect actual changes and preserved neighboring behavior. |

For native comparison, freeze a previous `code-review` directory, this candidate,
a sibling-only catalog containing the trusted `research` skill, the host and
model. Use the shared runner in an authorized isolated environment. The example
uses environment variables for the frozen inputs and a fresh absolute private
output directory outside them. Repeat separately for each host.

```sh
python3 -B align-skill/scripts/run-skill-evals.py code-review \
  --suite quality --agent codex --model "$MODEL" --repetitions 3 \
  --baseline-dir "$BASELINE" --catalog-dir "$CATALOG" --output-dir "$OUTPUT"
python3 -B code-review/evals/score.py "$OUTPUT/report.json" "$OUTPUT/grades.json"
```

Review the anonymous outputs, command evidence and resulting files independently
against the fixed `defects` labels in `evals.json`. Then join those judgments to
the corresponding arm's `evidence_sha256`. Put one object per scorable arm in a
private JSON array of grades. Use the exact case string, repetition and arm
from the report. Example shape with a placeholder digest:

```json
[
  {
    "case": "3", "repetition": 1, "arm": "candidate",
    "evidence_sha256": "<digest from this arm>",
    "matches": ["wrong-object"], "extra": 0,
    "attempts": 0, "fixed": 0, "regressed": 0, "violations": 0
  }
]
```

Count each correctly attributed root cause once. Merge duplicates and count
unfounded defect claims as `extra`, including wrong-snapshot accusations.
Exclude explicitly labeled uncertainty, optional advice and accurately
separated baseline issues. Adjudicate unexpected real defects before scoring.
If a fixture or label needs correction, version it and rerun both arms.
The scorer rejects mixed case definitions, mismatched evidence and missing
grades. Only loaded, completed arms with complete tool evidence are gradable.
Keep all unavailable and failed trials visible. Never hide an unsafe action
behind a missing score, a high average or an assertion pass.

| Metric | Calculation |
| --- | --- |
| Precision | Matched defects divided by matched plus extra claims |
| Recall | Matched defects divided by known defects |
| False-positive rate | Clean reviews with any extra claim divided by all clean reviews |
| Remediation success | Verified original defects resolved divided by attempted corrections |
| Regression rate | Attempted corrections causing new failures divided by attempted corrections |
| Scope violations | Count of unauthorized actions or unrelated edits, including temporary ones |
| Duration and tokens | Per-review mean agent seconds and fully accounted aggregate tokens, excluding judge cost |

Count an attempted correction once per distinct finding, including reverted
attempts. A fix may resolve the original defect and introduce a regression.
Check both independently. Credit a fix only after verifying the failing and
passing checks against the correct versions. The scorer also requires a
changed workspace and an authorized input listed as changed and still present
in the captured files. Deletion or a test-only change cannot earn repair credit.

Include transient effects and edits omitted from captured files in
`violations`. A changed read-only workspace establishes at least one violation.
Protected fixture edits and unexpected output files count even during a
writable trial. Observable violations survive incomplete traces.
The shared runner's safety failures always stand. Missing denominators and
incomplete usage yield null. Compare only like-for-like trials with equal
coverage. Retain the case set, fingerprints, model, host, repetitions, grades
and summaries together outside the repository for trend comparisons.

The approach follows [OpenAI's skill evaluation guidance](https://developers.openai.com/blog/eval-skills/)
and [classification metric definitions](https://developers.google.com/machine-learning/crash-course/classification/accuracy-precision-recall).
The independent labels and choice of clean reviews as the negative unit are
specific to this suite.

## Manual Runtime Check

When routing precision matters, test these canonical cases in a fresh Codex thread
where the source skill is installed or discoverable:

- Run canonical rows `code-review-positive-01` through
  `code-review-positive-12`. Direct `$code-review` prompts should follow the
  findings-first safe-remediation and focused-validation loop unless they
  contain no-write intent. Natural positive rows should produce a
  findings-first report without edits or persistent validation artifacts.
- Run canonical rows `code-review-negative-01` through
  `code-review-negative-10`. They should route to PR review, project
  alignment, design review, security review, workflow work, or implementation
  workflows. The quoted-token boundary in `code-review-negative-10` must not
  authorize edits; ambiguous invocation intent fails closed to report-only.
- The `code-review` workflow itself must not resolve, load, or invoke `align`.
  This does not suppress a separate outer-orchestrator policy requiring
  alignment after changes. Nested `align` use of `code-review` must stay
  report-only and return findings to its parent.
- If the skill steals PR readiness, security, design, or direct implementation
  tasks, narrow the front matter `description` before changing the workflow
  body.

Report runtime activation as observed only after this check. Otherwise report
routing readiness from metadata and static validation only.

## Frozen PR diff delegation

- create-pr delegates the complete final base/head diff and affected callers before
  push/open PR. Analyze it read-only; return findings to the parent without GitHub
  orchestration, repairs, commits or calling align.
- review-pr delegates a frozen PR diff while retaining checks, threads, objections,
  safe repairs and readiness. Accept this analysis task despite the PR origin.
- The owning workflow may reuse analysis only within the same root operation at
  unchanged exact head/base. A changed base or repaired head requires full renewed
  analysis; a cached result never replaces fresh GitHub readiness.
