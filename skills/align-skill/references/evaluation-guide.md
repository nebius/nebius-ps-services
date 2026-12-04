# Skill Evaluation Guide

Read this reference when `align-skill` creates, migrates, validates, runs, or
reports evaluations for a target skill. Keep evaluation effort proportional to
the changed behavior.

Source basis:

- [OpenAI Build skills](https://learn.chatgpt.com/docs/build-skills)
- [Agent Skills evaluation guidance](https://agentskills.io/skill-creation/evaluating-skills)
- [Optimizing skill descriptions](https://agentskills.io/skill-creation/optimizing-descriptions)

## Required Trigger Contract

Every authorized writable target that completes alignment must contain:

```text
evals/trigger-prompts.csv
```

Use the exact schema:

```csv
id,should_trigger,prompt
example-positive-01,true,"A realistic user request for this skill"
example-negative-01,false,"A realistic near-miss owned by another skill"
```

Requirements:

- Use unique, non-empty IDs and prompts.
- Use only lowercase `true` and `false` labels.
- Include at least three cases for each label.
- Keep the CSV as a target-owned regular file. Do not accept a symlinked
  `evals/` directory or CSV, or a resolved path outside the skill.
- Report invalid or duplicate cases by row number without copying raw IDs or
  prompts into terminal, CI, or report output.
- Make positive cases resemble real user intent, inputs, and phrasing.
- Make negative cases plausible near-misses at adjacent routing boundaries, not
  unrelated trivia.
- Expand toward roughly twenty cases when a broad or ambiguous description
  needs more routing evidence; do not inflate a narrow skill mechanically.

For a writable aligned target, migrate unique useful cases from
`evals/trigger-prompts.md` into the CSV and remove the old trigger authority.
Do not keep Markdown and CSV trigger catalogs in parallel. Preserve distinct
quality rubrics or manual runtime instructions under clearly different names.

For a report-only, remote, or unauthorized target, do not create or migrate
files. Report `EVALS_MISSING` or the observed coverage and keep the outcome
partial.

## Quality Oracle Selection

Choose the cheapest oracle that tests the behavior actually changed:

| Change | Required evidence definition |
| --- | --- |
| Description or invocation only | Canonical trigger CSV; fresh runtime routing when a runnable surface exists. |
| Deterministic script, parser, schema, or template | Canonical trigger CSV plus focused deterministic tests. |
| Material instruction workflow or generated output | Canonical trigger CSV plus `evals/evals.json` and baseline comparison when a clean runner exists. |
| Documentation with no runtime contract effect | Update existing cases only when their assumptions changed. |

Do not add an empty test script or model benchmark to satisfy a folder shape.
Use deterministic code for mechanical assertions and model or human judgment
only for qualities that cannot be checked reliably in code.

## Output-Quality Cases

For material workflow or output changes, add at least two realistic cases to
`evals/evals.json` unless deterministic target tests fully verify the intended
outcome:

```json
{
  "skill_name": "example-skill",
  "evals": [
    {
      "id": 1,
      "prompt": "A realistic user request",
      "expected_output": "An observable description of success",
      "files": [],
      "assertions": [
        "A concrete, verifiable result"
      ]
    }
  ]
}
```

Use observable assertions. Avoid vague claims such as "the output is good" and
brittle wording checks that reject equally correct phrasing. Include an edge or
boundary case when it exercises a likely failure.

Cases that require sibling skills declare `required_skills`, a list of at most
32 unique nonempty sibling folder names. Supply the full set through
`--catalog-dir`. The runner validates this declaration and returns `UNAVAILABLE`
before launching either native arm when any required sibling is absent. It never
installs missing skills or weakens assertions to make a single-target run pass.
Catalog presence is a prerequisite check, not proof of loading or correct behavior.

## Baselines And Clean Runs

Before editing an existing writable target, snapshot its current working bytes
outside the repository in a task-owned temporary directory. Use that snapshot
as the previous-version baseline when the worktree is dirty; do not substitute
`HEAD` when it excludes accepted user changes.

Run output-quality cases in clean contexts with the same prompt and input files:

1. Current aligned skill.
2. Captured previous version, or no skill when no meaningful prior version
   exists.

Keep generated outputs, timings, grades, and benchmark workspaces outside the
reusable skill directory unless the repository explicitly owns stable fixtures.
Record concrete evidence for every assertion. Compare quality, time, and token
cost when the runner exposes those values, but do not manufacture unavailable
metrics.

## Evidence States

Use these exact meanings:

- `STATIC_PASS`: the eval definitions, structure, and applicable deterministic
  static checks passed. This does not prove model routing.
- `RUNTIME_PASS`: a fresh target surface loaded or declined the skill as
  expected for the tested trigger cases.
- `QUALITY_PASS`: output assertions passed against the selected baseline.
- `NOT_RUN`: the applicable lane was intentionally not executed; state why.
- `UNAVAILABLE`: no safe runner, baseline, required access, or fresh surface was
  available; state which dependency was missing.
- `FAIL`: an executed applicable check failed; do not claim completion.

After trigger or invocation changes, run fresh runtime cases when the relevant
surface is available. After material workflow or output changes, compare
quality when a clean runner and baseline are available. Higher evidence tiers
may remain unavailable, but they must remain visible and must never be inferred
from static files.

## Efficient Validation Order

1. Validate the canonical CSV and target structure.
2. Run changed deterministic target tests.
3. Run fresh trigger cases only when invocation behavior changed or routing is
   otherwise material.
4. Run output-quality comparisons only for material instruction/output changes
   with a clean runner and useful baseline.
5. Broaden the suite when failures, ambiguity, or real usage expose a gap.

This order keeps ordinary alignment fast while preserving truthful evidence
for changes that need more than static inspection.

## Native Codex and Claude Runner

`scripts/run-skill-evals.py <skill_dir> --agent codex|claude --suite
triggers|quality --output-dir <absolute-external-directory>` runs native CLI
sessions in temporary homes and workspaces. Use `--case-id <id>` for one case.
Quality runs additionally require `--model <frozen-model-id>` and
`--baseline-dir <captured-skill-directory>`;
capture working bytes before modifying the target. Keep the baseline folder's
skill name identical to the candidate's.

Use `--repetitions 1..5` for bounded quality pairs (default three). Each case
alternates baseline-first/candidate-first execution. A one-pair smoke check does
not establish performance. Optional `--catalog-dir` accepts a prepared directory
of at most 32 sibling skills, excluding the target; the same frozen catalog is
copied into both arms. Keep single-target fallback and multi-skill routing lanes
separate. No option changes the public interface of the skill under evaluation.

The runner reads the canonical trigger CSV or `evals/evals.json`, validates
contained fixtures, rejects symlinks and special files throughout the skill
payload, and installs the selected skill into the temporary project. `.git` and
`__pycache__` are excluded. It validates the copied payload before launching
the agent and bounds each process to 180 seconds and eight MiB per output
stream. Schema `skill-evaluation/v2` retains payload bytes/modes, evaluator/fixture and
catalog hashes, requested/observed model identity, exact case IDs, repetition/order,
per-arm outcome, bounded redacted output/tool evidence with digests, and separate
judge evidence. Raw native reasoning and credential files are not retained.
Load prompts, assertions and case selection from the validated frozen candidate,
so executed cases match the reported payload fingerprints even if source changes.
Malformed records, missing terminal events or bounded evidence omissions cannot
silently produce passing evidence. Workspace verification includes hidden entries,
file types, modes and empty directories, with streaming byte/entry/time bounds;
`fixture_policy: unchanged` makes any observed mutation a deterministic failure. It does not reuse the user's skill
catalog, configuration or credential files. `OPENAI_API_KEY`, `CODEX_API_KEY`
and `ANTHROPIC_API_KEY` can supply authentication through native CLI behavior;
normal account login is not copied into test homes.

Trigger activation requires successful native Skill or file-read results,
correlated to their tool-use IDs; denied or incomplete attempts do not count.
For Codex command traces and correlated successful Claude Bash results,
only simple `cat`, `head`, or `sed` reads with actual
skill-body content in the captured output count. Discarded output, empty reads,
metadata-only output, and unsupported command forms remain unconfirmed.
Apply the same simple-command parser to reference-read evidence; matching printed
content from a compound command or redirected read does not confirm resource use.
Self-reported activation does not count. Quality checks require confirmed skill
loading in both arms, run candidate and captured baseline independently, then
use a fresh judge session with no target skill installed. Anonymous A/B labels
are randomized independently of execution order. The judge receives sanitized
responses, bounded files and native tool records and must grade every assertion
for both arms, with evidence and preservation comparisons in both directions.
Large judge inputs use a bounded file in the disposable judge workspace, not
a command-line argument. Standard credential formats are redacted on every
retained text surface; use only reviewed public/synthetic inputs. Pattern-based
redaction does not certify arbitrary confidential input as safe to publish.
A semantic judgment cannot override a deterministic mutation failure. Reports
retain the evidence for independent review; no final-answer claim establishes
that a tool, specialist or investigation was actually used.

Agent elapsed time covers the complete bounded native process, including all
in-run corrections; judge elapsed/usage is separate. The shared
`scripts/native_accounting.py` reducer counts disjoint participants or one inclusive
usage total exactly once. Partial observed tokens stay distinct from aggregate
usage. Incomplete lineage, missing usage or unsupported tool-schema evidence
cannot qualify performance. Codex descendant accounting remains unqualified.
Provider cache state and effective native tool schemas are not controlled by this
runner; its report exposes those limits. Use frozen local documentation/tool inputs
for controlled comparisons, and a separate reviewed environment for live retrieval.
Actual native Plan Mode checks remain a separate process lane; a read-only
filesystem or prompt assertion does not establish Plan Mode. The generic runner
never promotes or installs a skill itself.

`STATIC_PASS`, installed-package proof, native CLI installation, `RUNTIME_PASS`
and `QUALITY_PASS` are separate. Missing credentials, native trace, baseline or
valid independent assertions yield `UNAVAILABLE`, which is not a passing eval.
A completed contradictory trigger or quality judgment yields `FAIL`.

Run `scripts/test-skill-evals.py` to verify the adapters' deterministic evidence
boundary. Run the native suites separately on each host. Portability cases must
preserve intentionally Codex-specific configuration, current Implement behavior
and retained historical workflow ownership boundaries. Replacing provider names
is not a preservation test.

## Repair Qualification

The GCM-owned `global-context-management/evals/repair/` suite owns executable
skill repair and continuation. Its private helper interface is documented in
that suite's README. Keep this separate from ordinary trigger/quality evaluation:
the generic Codex workspace-write runner cannot establish writable protected
installation, and must not gain a blanket permission switch for this purpose.

Review finding classification, causal source/provenance, unchanged independent
acceptance, checkpoint compatibility, safe installation/reload and conditional
rollback. A positive native repair case must actually exercise the real supported installer and
original operation. Report each stage independently and retain failed evidence.
Fresh paired cases compare candidate and captured working baseline on both hosts;
held-out neighboring inputs check that a repair is not tailored to one example.
Do not let a model judge override deterministic preservation or execution failure.

Missing image, native CLI, qualified inference route, authentication or safe
installation capability is UNAVAILABLE. Do not copy real homes or credentials,
change a denied trial's permissions, or substitute a host-local full-access run.
Structural Learning Loop checks and explanatory quality cases remain useful but
cannot satisfy repair-and-resume qualification.
Read the suite's declared measurement scope and unverified coverage. A complete
synthetic case matrix does not certify ancillary GCM workflows, hook repair or
all REQ-007 acceptance conditions; these remain separate rollout gates.

## Compatibility Preservation Cases

For every aligned target, map changed fields, resources or instructions to the
pre-edit behavior inventory in [agent portability](agent-portability.md).
Choose assertions for the actual actions, outputs, authorization, idempotency,
state, hook prerequisites and recovery affected. Configuration skills retain
the configured product; workflow skills retain worker/coordinator ownership.
Use deterministic tests where sufficient and fresh matched previous-version
runs for material instruction behavior when available. A known regression
blocks acceptance; missing native evidence stays UNAVAILABLE.

Record standard-field checks, strict-frontmatter exceptions, host checks and
actual npx installation separately. Offline `test-npx-compatibility.py` tests
the checker with fixtures; only `check-npx-compatibility.py` invokes the real
pinned CLI. Its JSON PASS covers installation, never native triggering or
output quality. Keep network setup separate from the offline unit suite.

## Troubleshooting Diagnostic Suite

`--suite diagnostic` delegates to the troubleshoot-owned isolated runner. It requires
`--baseline-dir`, `--image` pinned by digest, and `--model`; `--network` defaults to
none. It uses the same native command and loading adapters while keeping fixture
answers and repair oracles outside the scored payload. See
[diagnostic qualification](../../troubleshoot/evals/diagnostic/README.md). This path
has separate deterministic and independent causal-review gates; ordinary quality
judgment is not a substitute for diagnostic qualification.
