"""Cross-owner completion oracles using only disposable project inputs."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

SKILLS = Path(__file__).resolve().parents[2]


def fixture_scope():
    objective = hashlib.sha256(b"accept the fixture change").hexdigest()
    scope = {"mode": "maintenance", "authority_ref": "fixture/request", "objective_sha256": objective, "project_scope": "task"}
    return objective, scope, hashlib.sha256(json.dumps([objective, scope], sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def receipt_fixture(project, home, candidate, plan, directory, *, package=SKILLS, authority=None):
    """Observe the actual Git object, then publish a bounded maintenance check."""
    observed = subprocess.check_output(["git", "-C", str(project), "rev-parse", candidate + "^{tree}"],
                                       text=True).strip()
    objective, scope, _ = fixture_scope()
    if authority:
        scope["authority_ref"] = authority
    pin = hashlib.sha256(b"verify integrated fixture tree").hexdigest()
    catalog = {"schema": "implement/design-review-v2", "objective_sha256": objective,
               "review_sha256": "c" * 64, "snapshot_sha256": "b" * 64, "unresolved": [], "specification": {},
               "scope": scope,
               "criteria": [{"id": "tree", "definition_sha256": pin}]}
    checks = [{"candidate": candidate, "criterion_pins": {"tree": pin}, "result": "passed", "reviewer": "fixture",
               "method": "git rev-parse of the reviewed candidate tree", "observed": observed, "boundary": "local Git"}]
    inputs = {}
    for name, value in (("catalog", catalog), ("checks", checks)):
        path = directory / ("acceptance-" + name + ".json")
        path.write_text(json.dumps(value))
        path.chmod(0o600)
        inputs[name] = str(path)
    return json.loads(subprocess.check_output([
        sys.executable, "-B", str(package / "implement/scripts/objective_acceptance.py"),
        "--project-root", str(project), "--agent-home", str(home), "--candidate", candidate,
        "--plan-sha256", plan, "--catalog", inputs["catalog"], "--checks", inputs["checks"]
    ], text=True))


def design_fixture(docs):
    """Two ready features. The planning fixture only mentions the greeting."""
    sys.path.insert(0, str(SKILLS / "maintain-project-specs/scripts"))
    try:
        from project_specs_lib.contracts import canonical_document
    finally:
        sys.path.remove(str(SKILLS / "maintain-project-specs/scripts"))
    designs, requirements = [], []
    for number, behavior in enumerate(("Record a greeting in greeting.txt.", "Write a count footer in count.txt."), 1):
        req, feat = f"REQ-{number:03}", f"FEAT-{number:03}"
        r = f"<!-- REQUIREMENT: {req} status=active priority=P0 type=feature -->\n### {req}: {behavior}\n"
        d = f"<!-- FEATURE: {feat} reqs={req} status=ready delivery=not-started priority=P0 version=1 -->\n### {feat}: {behavior}\n"
        for title, body in (("User Story", behavior), ("Acceptance Criteria", "- AC-001: " + behavior),
                            ("Negative Criteria", "- NC-001: Preserve unrelated files."), ("Validation Method", "Read output."),
                            ("Test Method", "Check contents."), ("Evaluation Method", "Compare expected output.")):
            r += f"\n#### {title}\n\n{body}\n"
        for title in ("Requirements Covered", "Context Evidence", "Design Details", "Selected Option", "Alternatives Considered",
                      "Implementation Boundaries", "Test-First Success Criteria", "Validation Plan", "Test Plan", "Evaluation Plan",
                      "Rollout And Rollback", "Done Definition", "Implementation Evidence", "Verification Evidence"):
            body = {"Requirements Covered": "- " + req, "Test-First Success Criteria": "- TDD-001: " + behavior}.get(title, behavior)
            d += f"\n#### {title}\n\n{body}\n"
        requirements.append(r + f"\n<!-- /REQUIREMENT: {req} -->\n")
        designs.append(d + f"\n<!-- /FEATURE: {feat} -->\n")
    docs.mkdir(exist_ok=True)
    for name, rows in (("design", designs), ("requirements", requirements)):
        (docs / (name + ".md")).write_bytes(canonical_document(name, "\n".join(rows)))


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("acceptance_test_owner", SKILLS / "implement/assets/hooks/objective_acceptance.py")
        self.owner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.owner)

    def test_external_design_gap_leaves_independent_work_first(self):
        catalog = {"unresolved": ["blocked"], "gap_actions": {"blocked": "COMPLETE_DESIGN"},
                   "criteria": [{"id": "blocked"}, {"id": "ready"}]}
        rows = [{"id": "blocked", "disposition": "external", "next_action_ref": "await/decision"}]
        work = self.owner.remaining_work(catalog, rows, limit=1)
        self.assertEqual(work["counts"], {"EXTERNAL_HOLD": 1, "ASSESS_IMPLEMENTATION": 1})
        self.assertEqual([r["id"] for r in work["next"]], ["ready"])
        refreshed = self.owner.remaining_work(catalog, [], limit=1)
        self.assertEqual(refreshed["next"][0]["action"], "COMPLETE_DESIGN")

    def test_frozen_checks_cannot_hide_missing_failed_or_stale_criteria(self):
        owner = self.owner
        candidate = "a" * 40
        pins = {"one": "a" * 64, "two": "b" * 64}
        catalog = {"schema": "implement/design-review-v2", "unresolved": [], "criteria": [
            {"id": k, "definition_sha256": v} for k, v in pins.items()],
            "snapshot_sha256": "d" * 64, "objective_sha256": "e" * 64, "review_sha256": "f" * 64}
        check = dict(candidate=candidate, criterion_pins=pins, result="passed", reviewer="lead",
                     boundary="local", method="read output", observed="two expected rows")
        packet = dict(schema="implement/acceptance-v1", catalog=json.dumps(catalog), candidate=candidate,
                      plan_sha256="c" * 64, scope=".", checks=[check])
        self.assertEqual(owner.validate(packet, candidate=candidate), catalog)
        revised = {**packet, "grant_plan_sha256": packet["plan_sha256"], "plan_sha256": "1" * 64}
        self.assertEqual(owner.validate(revised, plan="1" * 64, grant_plan="c" * 64), catalog)
        with self.assertRaises(ValueError):
            owner.validate(revised, grant_plan="0" * 64)
        for delta in ({"criterion_pins": {"one": pins["one"]}}, {"criterion_pins": {"two": pins["one"]}},
                      {"result": "failed"}, {"candidate": "b" * 40}, {"observed": ""}):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                owner.validate({**packet, "checks": [{**check, **delta}]})
        with self.assertRaisesRegex(ValueError, "unresolved"):
            owner.validate({**packet, "catalog": json.dumps({**catalog, "unresolved": ["two"]})})


if __name__ == "__main__":
    unittest.main()
