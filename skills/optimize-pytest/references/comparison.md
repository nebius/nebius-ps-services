# Comparing pytest runs

Use existing evidence first. Compare one frozen baseline with one candidate
for the same workload. A comparison can reject a timing claim. Acceptance
still requires review of the assertions, fixture isolation and project checks.

## Prepare evidence

Follow [safe measurement](safe-measurement.md) for preflight, inspected options,
timeouts and private storage. Set `optimizer_scripts` to the absolute directory
containing this skill's scripts. Use `comparison_dir` for the fresh private
temporary root, with independent mode-0700 `baseline` and `candidate` directories.
For each side set `perf_dir` to its directory. Use equivalent cache states.
Retain these files only for the authorized comparison.

Create `metadata.json` per side from actual evidence. The values below are
illustrative, including the sample count, metric names and identity labels.

```json
{
  "schema": "pytest-run/v1",
  "source": "baseline-tree",
  "base": "baseline-tree",
  "change": null,
  "context": {
    "inputs": "unmodified-input-fingerprint",
    "environment": "runner-and-environment-fingerprint",
    "command": "effective-selection-and-options-fingerprint",
    "cache": "cold",
    "resources": "serial-runner-class",
    "instrumentation": "wall-time-only"
  },
  "wall_seconds": [10.2, 10.5, 10.1],
  "minimum_change_pct": null,
  "correctness": "passed",
  "coverage": {"status": "passed", "metrics": {"line": [92, 100], "branch": [17, 20]}}
}
```

- Bind `source` to actual bytes including dirty and generated inputs. Both
  `base` values equal the baseline source. Use `change: null` for unchanged
  source. For a different candidate, identify the reviewed optimization delta
  in `change`. Exclude only that delta from the common `inputs` fingerprint.
- Use nonempty opaque identity strings. Include relevant tests, shared fixtures,
  dependencies, plugins, configuration, guard settings, data, runner limits,
  worker topology and reporting mode in the appropriate fingerprints. Normalize
  equivalent temporary paths. Do not persist environment dumps or credentials.
- `wall_seconds` contains at least three positive, independent end-to-end
  samples from successful, equivalent runs. Do not copy recorder durations,
  mix instrumentation modes, drop outliers or include empty selections.
  Record the same predeclared positive minimum percentage on both sides,
  or `null` when the project has no threshold.
- Supply `correctness` and coverage `status` from independent project gates
  as `passed`, `failed` or `unknown`. Use `not_required` only for coverage when
  no applicable gate exists. Supply all comparable metrics as integer
  [covered, eligible] pairs. Use `[0, 0]` only for a verified empty scope.
  An empty metrics object requires an explicit coverage disposition other
  than `passed`. Never downgrade a required gate to obtain a result.
- Recheck actual inputs before and after measurement and on resume. The
  helper compares supplied records offline. It cannot discover stale labels,
  inspect a checkout or prove that a test assertion was meaningful.

## Record missing outcomes

Reuse equivalent existing per-test evidence when available. Otherwise run one
fresh serial diagnostic per side after inspecting the command. Use the same
bounded target, working directory, imports, plugins, resource limits and safety
options as the timing runs. Preserve the independent native correctness command.
Reconstruct required options and guards explicitly as described in the
[effective arguments example](safe-measurement.md#effective-arguments-before-every-diagnostic).
The recorder rejects inherited `addopts` and startup argument changes, even
when an added path also appears as an option value or a repeated target.
If an equivalent serial run cannot be performed safely, report the missing proof.

```bash
"$pytest_python" -B "${optimizer_scripts:?}/record_run.py" \
  --output "${perf_dir:?}/observation.json" -- "${pytest_base_args[@]}" \
  -q -o "cache_dir=${perf_dir}/record-cache" "${pytest_target:?}"
```

The recorder calls [pytest once with a reporting plugin](https://docs.pytest.org/en/stable/how-to/usage.html#calling-pytest-from-python-code).
It follows the working-directory import behavior of `python -m pytest`,
including interpreter safe-path settings. It returns pytest's exit status
and refuses unsafe or existing output paths. The examples assume the
repository's Unix validation environments and pytest 9.1.1. If explicit
selection cannot be established, stop and use existing evidence.
Observe the process deadline even during collection. Console output and other
plugin artifacts remain under the project's controls. Redact diagnostics and
never use sensitive values in test IDs. ID and reason digests are private
comparison data and can reveal repeated values.

For external evidence produce `observation.json` with these exact fields.

- `schema` is `pytest-observation/v1`. `complete` is true only after complete
  collection and execution. Include integer `exit_code` and `deselected`.
- `selected` lists expected ID strings with repetitions from an independent
  selection inventory. For parallel evidence use the intended suite once,
  before distribution. Keep all shard names and their actual executions.
- `shards` maps each shard name (`serial` for a serial run) to a list of
  `{"id": "...", "phases": [...]}` entries. Retain occurrence order per
  ID and shard. The recorder uses hexadecimal SHA-256 of each UTF-8 node ID.
- Each phase carries `phase`, `outcome` and nonnegative `seconds`. Record setup,
  call and teardown in order. Omit call only when setup did not pass.
  Outcomes are `passed`, `failed`, `skipped`, `xfailed` or `xpassed`. The last
  three include a `reason` digest. A strict unexpected pass fails the gate.
  Mark collection gaps, unaccounted retries or unsupported events incomplete.
  Require a baseline with at least one passing call. An all-skipped selection
  cannot establish a speedup.

## Assemble one run

Verify the observation belongs to this exact side and selection before
combining it with the separate timing and gate evidence. Use the trusted
skill scripts directory. Both inputs follow the comparator's file and JSON
checks. Duplicate keys and an existing `observation` in metadata stop assembly.

```bash
(
  umask 077
  "$pytest_python" -I -B - "${perf_dir:?}" "${optimizer_scripts:?}" <<'PY'
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
from compare_runs import read_record

root = Path(sys.argv[1])
try:
    run = read_record(root / "metadata.json")
    if not isinstance(run, dict) or "observation" in run:
        raise ValueError
    run["observation"] = read_record(root / "observation.json")
    encoded = json.dumps(run, allow_nan=False)
    with (root / "run.json").open("x", encoding="utf-8") as output:
        output.write(encoded)
except (OSError, ValueError, RecursionError):
    raise SystemExit("Cannot assemble fresh evidence. Check inputs and destination.")
PY
)
```

## Compare offline

```bash
"$pytest_python" -I -B "${optimizer_scripts:?}/compare_runs.py" \
  "${comparison_dir:?}/baseline/run.json" "$comparison_dir/candidate/run.json"
```

Use regular JSON files up to 128 MiB each. A completed comparison exits zero
and prints a JSON decision. Inspect `verdict` and `reasons` even on zero exit.
CLI misuse exits nonzero. Never use process success as project acceptance.

| Verdict | Meaning |
| --- | --- |
| `NOT_COMPARABLE` | Invalid, incomplete or incompatible evidence, including a failing baseline, changed selection or different skip reason alone. |
| `REGRESSED` | A matched candidate loses passing phases, fails a gate, loses coverage or is measurably slower. |
| `INCONCLUSIVE` | Neither direction meets the project threshold or the default ranges overlap. |
| `IMPROVED` | Correctness evidence matches and the timing gain clears the decision rule. |

Only comparable timings have a non-null `gain_pct`. Compute it as
`100 × (baseline median − candidate median) / baseline median`. Apply the
project minimum inclusively in either direction. Without one, require one
sample range to lie strictly below the other. Touching ranges overlap.
Report both sample counts, ranges, medians and median absolute deviations
in seconds. These are decision rules, not statistical significance tests.
