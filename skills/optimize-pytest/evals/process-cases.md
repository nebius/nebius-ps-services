# Supplemental Process Cases

These cases preserve detailed workflow and output-quality expectations.
`trigger-prompts.csv` is the sole canonical trigger authority; this document
does not define skill routing.

Output assertions live in `evals.json`; executable command regressions live in
`scripts/test_measurement_examples.py`. Do not infer quality from routing checks.

## Manual Runtime Check

Test these prompts in a fresh Codex session where the source skill is installed
or discoverable:

- Run canonical rows `pytest-opt-positive-01` through
  `pytest-opt-positive-10`. They should load `optimize-pytest` and follow its
  static preflight, safe measurement, cumulative-cost, and comparability
  workflow.
- Run canonical rows `pytest-opt-negative-01` through
  `pytest-opt-negative-09`. They should route to scaffolding, troubleshooting,
  general review, production performance, project testing, or workflow skills.
  The paired context boundaries `pytest-opt-positive-09` versus
  `pytest-opt-negative-07` and `pytest-opt-positive-10` versus
  `pytest-opt-negative-09` must depend on explicit pytest-suite scope.
- Ambiguous prompts should stay report-only until the user clearly asks for
  changes.
- Exercise the comparison and ordinary development rows. Missing per-test
  results may warrant a separate diagnostic for a pytest timing question.
  Routine Implement testing and Align coverage checks do not trigger it.

For output quality, use the paired cases in `evals.json` against the same
inputs. Verify that the agent catches changed skips, stale baselines and
missing shard members even when the headline time improves. Record separate
results for fixture checks, trigger behavior and observed agent output.

Report implicit activation as observed only after this check. Otherwise report
routing readiness from metadata inspection and static validation.
