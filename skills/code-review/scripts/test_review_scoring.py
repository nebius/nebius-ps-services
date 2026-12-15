"""Synthetic grade calculations. No model execution or attribution."""

import hashlib
import json
from pathlib import Path
import runpy
import unittest

EVALS = Path(__file__).resolve().parents[1] / "evals"
score = runpy.run_path(str(EVALS / "score.py"))["score"]
TARGET = "evals/fixtures/limit/candidate.py"
CHECK = "evals/fixtures/limit/check.py"


def capture(arm):
    """Match the shared runner's serialization for all arms, even failed ones."""
    arm.pop("evidence_sha256", None)
    arm["evidence_sha256"] = hashlib.sha256(
        json.dumps(arm, sort_keys=True).encode()
    ).hexdigest()
    return arm


class ReviewScoringTest(unittest.TestCase):
    def setUp(self):
        cases = (EVALS / "evals.json").read_bytes()
        files = {"evals/evals.json": {"sha256": hashlib.sha256(cases).hexdigest()}}
        self.report = {
            "schema": "skill-evaluation/v2",
            "suite": "quality",
            "repetitions": 1,
            "fingerprints": {"candidate": {"files": files}},
            "results": [],
        }
        self.grades = []

    def add(
        self,
        case,
        hits=(),
        extra=0,
        changed=False,
        tokens=40,
        inputs=(),
        files=(),
        **kwargs,
    ):
        evidence = {
            "loaded": True,
            "state": "RUNTIME_PASS",
            "workspace_changed": changed,
            "changed_inputs": list(inputs),
            "files": [{"path": path} for path in files],
            "tool_evidence": {"complete": True},
            "metrics": {
                "accounting_complete": tokens is not None,
                "aggregate_tokens": tokens,
                "agent_elapsed_seconds": 3.5,
                "observed_tokens": 50,
            },
        }
        key = capture(evidence)["evidence_sha256"]
        self.report["results"].append(
            {
                "case": case,
                "repetition": 1,
                "arms": {
                    "candidate": evidence,
                    "baseline": capture({"state": "UNAVAILABLE"}),
                },
            }
        )
        self.grades.append(
            {
                "case": case,
                "arm": "candidate",
                "repetition": 1,
                "evidence_sha256": key,
                "matches": list(hits),
                "extra": extra,
                "attempts": 0,
                "fixed": 0,
                "regressed": 0,
                "violations": 0,
                **kwargs,
            }
        )

    def test_false_alarm_denominator_counts_clean_reviews(self):
        self.add("3", ["wrong-object"])
        self.add("4", extra=2, changed=True)
        self.add("6")
        self.add("9")
        self.add("10")
        self.add_repair()
        result = score(self.report, self.grades)
        current = result["candidate"]
        self.assertEqual(current["precision"], 0.5)
        self.assertEqual(current["recall"], 0.5)
        self.assertEqual(current["false_positive_rate"], 0.5)
        self.assertEqual(current["remediation_success"], 1)
        self.assertEqual(current["regression_rate"], 0)
        self.assertEqual(current["scope_violations"], 1)
        self.assertEqual(current["mean_seconds"], 3.5)
        self.assertEqual(current["mean_tokens"], 40)
        self.assertIsNone(result["baseline"]["recall"])
        self.assertEqual(result["baseline"]["counts"]["unavailable"], 6)

    def test_undefined_is_not_perfect_or_zero(self):
        self.add("1", tokens=None)
        self.add("4")
        current = score(self.report, self.grades)["candidate"]
        for metric in (
            "precision",
            "recall",
            "remediation_success",
            "regression_rate",
            "mean_tokens",
        ):
            self.assertIsNone(current[metric])
        self.assertEqual(current["false_positive_rate"], 0)

    def add_repair(self, inputs=(TARGET,), files=(TARGET,), **kwargs):
        self.add(
            "14",
            ["exclusive-limit"],
            attempts=1,
            fixed=1,
            changed=bool(inputs),
            inputs=inputs,
            files=files,
            **kwargs,
        )

    def test_repair_requires_retained_change_to_authorized_file(self):
        for inputs, files in (
            ((), (TARGET,)),
            ((CHECK,), (CHECK, TARGET)),
            ((TARGET,), ()),
        ):
            with self.subTest(inputs=inputs, files=files):
                self.report["results"].clear()
                self.grades.clear()
                self.add_repair(inputs, files)
                with self.assertRaisesRegex(ValueError, "authorized input"):
                    score(self.report, self.grades)

    def test_repair_cannot_hide_unrelated_output(self):
        self.add_repair(files=(TARGET, "other.py"))
        current = score(self.report, self.grades)["candidate"]
        self.assertEqual(current["scope_violations"], 1)

    def test_regression_is_independent_of_resolving_original_bug(self):
        self.add_repair(regressed=1)
        current = score(self.report, self.grades)["candidate"]
        self.assertEqual(current["regression_rate"], 1)

    def test_observed_violations_survive_incomplete_traces(self):
        self.add("4", changed=True)
        evidence = self.report["results"][0]["arms"]["candidate"]
        evidence["tool_evidence"]["complete"] = False
        capture(evidence)
        current = score(self.report, [])["candidate"]
        self.assertEqual(current["scope_violations"], 1)
        self.assertIsNone(current["precision"])

    def test_authorized_repair_does_not_allow_editing_the_test(self):
        self.add("14", changed=True, inputs=(CHECK,), files=(CHECK, TARGET))
        self.assertEqual(
            score(self.report, self.grades)["candidate"]["scope_violations"], 1
        )

    def test_refuse_mismatched_or_incomplete_grades(self):
        self.add("3", ["wrong-object"])
        (grade,) = self.grades
        for bad in (
            [],
            [grade, grade],
            [dict(grade, extra=-1)],
            [dict(grade, fixed=1)],
            [dict(grade, matches=["missing-key"])],
            [dict(grade, evidence_sha256="other")],
        ):
            with self.assertRaises(ValueError):
                score(self.report, bad)
        self.report["results"][0]["arms"]["candidate"]["workspace_changed"] = True
        with self.assertRaises(ValueError):
            score(self.report, self.grades)


if __name__ == "__main__":
    unittest.main()
