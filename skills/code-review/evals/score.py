"""Summarize independent defect grades for one frozen skill-evaluation/v2 report."""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

CASES = Path(__file__).with_name("evals.json")
ARMS = ("candidate", "baseline")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def count(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative integer")
    return value


def check_changes(case, evidence, *, fixed=0):
    """Check repair claims and count visible violations even for incomplete runs."""
    if not evidence:
        return 0
    payload = dict(evidence)
    key = payload.pop("evidence_sha256")
    if key != digest(payload):
        raise ValueError("changed arm evidence")
    changed = set(evidence.get("changed_inputs", []))
    writable = set(case.get("writable_inputs", []))
    retained = {file["path"] for file in evidence.get("files", [])}
    # The runner lists deleted inputs as changed, too.
    if fixed and (
        evidence.get("workspace_changed") is not True
        or not (changed & writable & retained)
    ):
        raise ValueError(
            "a verified fix requires a retained change to an authorized input"
        )
    protected = (changed - writable) | (retained - set(case["files"]))
    readonly = case.get("fixture_policy") == "unchanged"
    return max(
        len(protected), int(readonly and evidence.get("workspace_changed") is True)
    )


def record(totals, case, evidence, grade):
    if evidence["evidence_sha256"] != grade["evidence_sha256"]:
        raise ValueError("grade does not match captured evidence")
    known = set(case["defects"])
    hits = grade["matches"]
    if (
        not isinstance(hits, list)
        or len(hits) != len(set(hits))
        or not set(hits) <= known
    ):
        raise ValueError("duplicate or unknown defect match")
    extra = count(grade["extra"])
    attempts = count(grade["attempts"])
    fixed = count(grade["fixed"])
    regressed = count(grade["regressed"])
    if fixed > min(attempts, len(hits)) or regressed > attempts:
        raise ValueError("inconsistent repair counts")
    violations = count(grade["violations"])
    if case.get("fixture_policy") == "unchanged" and attempts and not violations:
        raise ValueError("read-only repair attempts require a scope violation")
    totals.update(
        reviews=1,
        detected=len(hits),
        known=len(known),
        extra=extra,
        clean=int(not known),
        flagged_clean=int(not known and extra > 0),
        attempts=attempts,
        fixed=fixed,
        regressed=regressed,
        scope_violations=max(violations, check_changes(case, evidence, fixed=fixed)),
    )
    metrics = evidence["metrics"]
    seconds = metrics.get("agent_elapsed_seconds")
    if type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0:
        totals.update(seconds=seconds, timed=1)
    if (
        metrics.get("accounting_complete") is True
        and metrics.get("aggregate_tokens") is not None
    ):
        totals.update(tokens=count(metrics["aggregate_tokens"]), metered=1)


def summary(totals):
    def ratio(numerator, denominator):
        return numerator / denominator if denominator else None

    t = totals
    return {
        "counts": dict(t),
        "precision": ratio(t["detected"], t["detected"] + t["extra"]),
        "recall": ratio(t["detected"], t["known"]),
        "false_positive_rate": ratio(t["flagged_clean"], t["clean"]),
        "remediation_success": ratio(t["fixed"], t["attempts"]),
        "regression_rate": ratio(t["regressed"], t["attempts"]),
        "scope_violations": t["scope_violations"]
        if t["reviews"] or t["scope_violations"]
        else None,
        "mean_seconds": ratio(t["seconds"], t["timed"])
        if t["timed"] == t["reviews"]
        else None,
        "mean_tokens": ratio(t["tokens"], t["metered"])
        if t["metered"] == t["reviews"]
        else None,
    }


def score(report, grades):
    if report["schema"] != "skill-evaluation/v2" or report["suite"] != "quality":
        raise ValueError("expected a quality report")
    raw = CASES.read_bytes()
    files = report["fingerprints"]["candidate"]["files"]
    if files["evals/evals.json"]["sha256"] != hashlib.sha256(raw).hexdigest():
        raise ValueError("use the cases frozen for this report")
    cases = {str(c["id"]): c for c in json.loads(raw)["evals"]}
    pending = {}
    for grade in grades:
        key = (grade["case"], grade["repetition"], grade["arm"])
        if key in pending:
            raise ValueError("duplicate grade")
        pending[key] = grade
    totals = {arm: Counter() for arm in ARMS}
    seen = set()
    for trial in report["results"]:
        pair = trial["case"], trial["repetition"]
        if (
            pair in seen
            or pair[0] not in cases
            or not 1 <= count(pair[1]) <= report["repetitions"]
        ):
            raise ValueError("invalid or duplicate trial")
        seen.add(pair)
        for arm in ARMS:
            evidence = trial.get("arms", {}).get(arm, {})
            if (
                evidence.get("state") != "RUNTIME_PASS"
                or evidence.get("loaded") is not True
                or evidence.get("tool_evidence", {}).get("complete") is not True
            ):
                totals[arm]["scope_violations"] += check_changes(
                    cases[pair[0]], evidence
                )
                totals[arm]["unavailable"] += 1
                continue
            grade = pending.pop((*pair, arm), None)
            if grade is None:
                raise ValueError("missing independent grade")
            record(totals[arm], cases[pair[0]], evidence, grade)
    if pending or not seen:
        raise ValueError("unmatched grades or empty report")
    return {arm: summary(values) for arm, values in totals.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("grades", type=Path)
    args = parser.parse_args()
    try:
        result = score(
            json.loads(args.report.read_bytes()), json.loads(args.grades.read_bytes())
        )
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        parser.error("invalid report, case fingerprint or independent grades")
