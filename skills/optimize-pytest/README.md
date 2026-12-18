# Optimize Pytest

## Using this skill

From the project in its task worktree, run `$optimize-pytest` with the slow test
command. Compare setup, collection and test timings against the same cases after each
change.

`optimize-pytest` is an implicitly invokable skill for measuring, reviewing,
and safely improving pytest suite performance in existing Python applications.

It separates startup, collection, setup, call, and teardown costs; ranks
cumulative contributors; preserves test selection and outcomes; and treats
parallelism, affected-test selection, sharding, coverage, and build-system
changes as evidence-gated escalations.

## Comparing a proposed optimization

Start with a performance question such as “Which fixture costs the most
over a week of focused pytest runs?” Keep the frequency estimate separate
from a measured wall-time change. Ordinary Implement and Align runs do not
need an extra optimization step.

Follow the [comparison guide](references/comparison.md) to prepare matched
records. From the skill directory, compare supplied evidence offline with
`python3 -I -B scripts/compare_runs.py baseline.json candidate.json`.
This optional helper uses only the standard library. It reports `IMPROVED`,
`REGRESSED`, `INCONCLUSIVE` or `NOT_COMPARABLE` with reasons. Check the
verdict and confirm project gates independently.

If per-test results are missing, the optional serial recorder uses the
project's existing pytest environment. It executes test code. Read the
[measurement safeguards](references/safe-measurement.md) first. Supply the
inspected options and targets explicitly and keep diagnostic timings separate.
The assembly example rejects duplicate fields and conflicting observations.
Neither helper installs plugins or modifies CI.

## Files

- `SKILL.md`: runtime workflow, boundaries, guardrails, and output contract.
- `agents/openai.yaml`: UI metadata and implicit invocation policy.
- `references/safe-measurement.md`: safe measurement and comparison guidance.
- `references/comparison.md`: evidence format, recorder and comparator examples.
- `references/optimization-playbook.md`: ordered diagnosis and remediation
  rubric.
- `references/scaling-and-ci.md`: xdist, testmon, lanes, sharding, coverage,
  governance, and Pants guidance.
- `evals/trigger-prompts.csv`: canonical should-trigger, should-not-trigger, and boundary
  examples.
- `evals/process-cases.md`: supplemental workflow and runtime-check cases.

## Boundaries

- Use `python-project` for Python project scaffolding.
- Use `troubleshoot` when failure, hangs, or flakiness are the primary problem.
- Use `code-review` for generic implementation review.
- Use `github-workflows` for substantive GitHub Actions changes after the test
  performance requirements are defined.

## Evidence And Source Checks

Keep architecture layers separate from speed and external-access properties.
Preserve exact selected test identities, not just equal counts. Diagnostic
commands reconstruct inspected effective arguments without dropping guards, keep
failed-test reruns bounded, and place coverage data and reports in task storage.

Install `../python-project/scripts/requirements-test.txt` in a disposable
validation environment, then run `scripts/test_measurement_examples.py`. Its
examples require pytest, pytest-cov, pytest-socket, pytest-xdist and pytest-testmon.
It runs documented examples against local fixtures and uses synthetic wall
times for deterministic comparison tests. It never benchmarks a real project
or enables live infrastructure. `evals/evals.json` defines separate quality cases.
