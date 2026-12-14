"""Compare two supplied pytest-run/v1 records offline, using only the standard library."""

import argparse
from collections import Counter
from fractions import Fraction
import json
import math
import os
import stat
from statistics import median


class EvidenceError(ValueError):
    """Only fixed, public reason codes may reach the caller."""


def require(condition, reason):
    if not condition:
        raise EvidenceError(reason)


def fields(value, names):
    require(
        isinstance(value, dict) and value.keys() == set(names.split()), "invalid_fields"
    )


def token(value):
    require(
        isinstance(value, str) and value.strip() and len(value) <= 1024,
        "invalid_identity",
    )
    return value


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def unique_object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate_key")
    return result


def read_record(path):
    # An input should never initiate a pipe read, import pytest or open another file.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        limit = 128 * 1024 * 1024
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_size <= limit, "invalid_file")
        raw = stream.read(limit + 1)
        require(len(raw) <= limit, "invalid_file")
    return json.loads(raw, object_pairs_hook=unique_object)


def phase_signature(phases):
    """Duration can change, but phase, outcome and skip/xfail reason must match."""
    require(isinstance(phases, list) and len(phases) in (2, 3), "incomplete_phases")
    result = []
    for report in phases:
        require(isinstance(report, dict), "invalid_phase")
        outcome = report.get("outcome")
        reasoned = outcome in ("skipped", "xfailed", "xpassed")
        fields(report, "phase outcome seconds" + (" reason" if reasoned else ""))
        require(reasoned or outcome in ("passed", "failed"), "unknown_outcome")
        require(number(report["seconds"]), "invalid_duration")
        reason = token(report["reason"]) if reasoned else None
        result.append((report["phase"], outcome, reason))
    order = ["setup", "teardown"]
    if result[0][1] == "passed":
        order.insert(1, "call")
    require([phase for phase, _, _ in result] == order, "incomplete_phases")
    return tuple(result)


def observation(data):
    fields(data, "schema complete exit_code selected deselected shards")
    require(
        data["schema"] == "pytest-observation/v1" and data["complete"] is True,
        "incomplete_observation",
    )
    require(
        type(data["exit_code"]) is int and data["exit_code"] in (0, 1), "invalid_exit"
    )
    require(
        type(data["deselected"]) is int and data["deselected"] >= 0, "invalid_count"
    )
    require(isinstance(data["selected"], list) and data["selected"], "empty_selection")
    expected = Counter(token(item) for item in data["selected"])
    require(isinstance(data["shards"], dict) and data["shards"], "missing_shards")
    actual, membership, results = Counter(), Counter(), {}
    failed = False
    for shard, tests in data["shards"].items():
        token(shard)
        require(isinstance(tests, list) and tests, "missing_shard_results")
        for test in tests:
            fields(test, "id phases")
            node = token(test["id"])
            signature = phase_signature(test["phases"])
            actual[node] += 1
            membership[shard, node] += 1
            results[shard, node, membership[shard, node]] = signature
            failed |= any(status == "failed" for _, status, _ in signature)
    require(actual == expected, "shard_selection")
    return membership, results, failed or data["exit_code"] != 0


def coverage(data):
    fields(data, "status metrics")
    require(data["status"] in ("passed", "failed", "not_required"), "coverage_unknown")
    metrics = data["metrics"]
    require(isinstance(metrics, dict), "invalid_coverage")
    require(data["status"] != "passed" or metrics, "missing_coverage")
    fractions = {}
    for name, counts in metrics.items():
        token(name)
        require(
            isinstance(counts, list)
            and len(counts) == 2
            and all(type(n) is int for n in counts)
            and 0 <= counts[0] <= counts[1],
            "invalid_coverage",
        )
        fractions[name] = Fraction(*counts) if counts[1] else None
    return fractions


def validate(run):
    fields(
        run,
        "schema source base change context wall_seconds minimum_change_pct "
        "correctness coverage observation",
    )
    require(run["schema"] == "pytest-run/v1", "unknown_schema")
    token(run["source"])
    token(run["base"])
    fields(run["context"], "inputs environment command cache resources instrumentation")
    for value in run["context"].values():
        token(value)
    threshold = run["minimum_change_pct"]
    require(
        threshold is None or (number(threshold) and threshold > 0), "invalid_threshold"
    )
    samples = run["wall_seconds"]
    require(isinstance(samples, list) and len(samples) >= 3, "insufficient_samples")
    require(all(number(n) and n > 0 for n in samples), "invalid_sample")
    require(run["correctness"] in ("passed", "failed"), "correctness_unknown")
    members, results, failed = observation(run["observation"])
    failed |= run["correctness"] == "failed"
    return members, results, failed, coverage(run["coverage"])


def summary(samples, middle):
    return {
        "samples": len(samples),
        "range": [min(samples), max(samples)],
        "median": float(middle),
        "mad": float(median(abs(Fraction(str(n)) - middle) for n in samples)),
    }


def decision(verdict, *reasons):
    return {"verdict": verdict, "reasons": list(reasons), "gain_pct": None}


def passed_phases(signature):
    return {phase for phase, outcome, _ in signature if outcome == "passed"}


def compare(before, after):
    left, prior, failed, old_metrics = validate(before)
    right, current, failing, new_metrics = validate(after)
    require(
        before["source"] == before["base"] == after["base"]
        and before["change"] is None,
        "stale_base",
    )
    if after["source"] != before["source"]:
        require(after["change"] is not None, "undeclared_change")
        token(after["change"])
    else:
        require(after["change"] is None, "inconsistent_source")
    require(not failed and before["coverage"]["status"] != "failed", "baseline_failed")
    require(
        any("call" in passed_phases(row) for row in prior.values()), "no_passing_calls"
    )
    for key, value in before["context"].items():
        require(after["context"][key] == value, "drift_" + key)
    threshold = before["minimum_change_pct"]
    require(threshold == after["minimum_change_pct"], "threshold_changed")
    require(
        left == right
        and before["observation"]["deselected"] == after["observation"]["deselected"],
        "selection_changed",
    )
    losses = []
    if failing:
        losses.append("correctness")
    if any(passed_phases(prior[k]) - passed_phases(current[k]) for k in prior):
        losses.append("outcomes")
    if after["coverage"]["status"] == "failed":
        losses.append("coverage_gate")
    common = old_metrics.keys() & new_metrics.keys()
    if any(
        old_metrics[key] is not None
        and new_metrics[key] is not None
        and new_metrics[key] < old_metrics[key]
        for key in common
    ):
        losses.append("coverage_loss")
    if losses:
        return decision("REGRESSED", *losses)
    require(current == prior, "outcomes_changed")
    require(
        after["coverage"]["status"] == before["coverage"]["status"]
        and old_metrics.keys() == new_metrics.keys(),
        "coverage_scope",
    )
    for name, old in old_metrics.items():
        new = new_metrics[name]
        require((old is None) == (new is None), "coverage_denominator")

    # Preserve decimal boundaries, including the midpoint of even-sized samples.
    old = median(Fraction(str(n)) for n in before["wall_seconds"])
    new = median(Fraction(str(n)) for n in after["wall_seconds"])
    baseline = summary(before["wall_seconds"], old)
    candidate = summary(after["wall_seconds"], new)
    gain = 100 * (old - new) / old
    if threshold is None:
        separated = (
            candidate["range"][1] < baseline["range"][0]
            or baseline["range"][1] < candidate["range"][0]
        )
        reason = "separated_ranges" if separated else "overlapping_ranges"
    else:
        separated = abs(gain) >= Fraction(str(threshold))
        reason = "threshold_met" if separated else "below_threshold"
    verdict = "INCONCLUSIVE"
    if separated:
        verdict = "IMPROVED" if gain > 0 else "REGRESSED"
    return {
        **decision(verdict, reason),
        "gain_pct": float(gain),
        "baseline": baseline,
        "candidate": candidate,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline")
    parser.add_argument("candidate")
    args = parser.parse_args()
    try:
        result = compare(read_record(args.baseline), read_record(args.candidate))
    except EvidenceError as error:
        result = decision("NOT_COMPARABLE", str(error))
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        result = decision("NOT_COMPARABLE", "invalid_input")
    print(json.dumps(result, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
