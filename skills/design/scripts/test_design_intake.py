#!/usr/bin/env python3
"""Coverage, source isolation, timing and supplementary publication oracles."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import design_intake as intake


def fixture():
    rows = [{"path": "draft.md", "status": "source", "sha256": "a" * 64}]
    inventory = {
        "schema": "design/source-inventory-v1",
        "sources": rows,
        "snapshot_sha256": intake.canonical_digest(rows),
    }
    review = {
        "schema": "design/review-v1",
        "snapshot_sha256": inventory["snapshot_sha256"],
        "source_reviews": {
            "draft.md": {"disposition": "reviewed", "reason": "All obligations mapped."}
        },
        "evidence": [
            {
                "id": "EV-001",
                "kind": "local",
                "reference": "draft.md#behavior",
                "claim": "Product intent",
                "checked_at": "2026-11-23",
                "version": "frozen source",
            }
        ],
        "items": [
            {
                "id": "ITEM-001",
                "kind": "requirement",
                "layer": "API",
                "summary": "Create project",
                "status": "supported",
                "rationale": "Accepted draft behavior",
                "validation": "Integration check",
                "sources": [{"path": "draft.md", "locator": "#behavior"}],
                "evidence": ["EV-001"],
                "requirements": ["REQ-001"],
                "features": ["FEAT-001"],
            }
        ],
        "findings": [],
        "roadmap": {
            "mode": "derived",
            "rationale": "First observable outcome",
            "phases": [{"id": "Core", "depends_on": [], "exit_criteria": ["ITEM-001"]}],
            "slices": [
                {
                    "id": "SLICE-001",
                    "phase": "Core",
                    "depends_on": [],
                    "criteria": ["ITEM-001"],
                }
            ],
        },
    }
    return inventory, review


class DesignIntakeTests(unittest.TestCase):
    def write_two_feature_design(self):
        path = Path(__file__).resolve().parents[2] / "implement/scripts/test_objective_acceptance.py"
        spec = importlib.util.spec_from_file_location("coverage_fixture", path)
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        docs = self.target / "docs"
        helper.design_fixture(docs)
        return docs

    def test_catalog_respects_canonical_readiness_and_migrated_record_ids(self):
        docs = self.write_two_feature_design()
        requirements = (docs / "requirements.md").read_bytes().replace(b"REQ-", b"TI-REQ-")
        design = (docs / "design.md").read_bytes().replace(b"REQ-", b"TI-REQ-").replace(b"FEAT-", b"TI-DES-")
        design = design.replace(b"reqs=TI-REQ-002 status=ready", b"reqs=TI-REQ-002 status=stale")
        pair = intake.inspect_pair_bytes(requirements, design)
        inventory, review = fixture()
        item = review["items"][0]
        item.update(requirements=["TI-REQ-001"], features=["TI-DES-001"])
        catalog = intake.dispatch_catalog(inventory, review, "a" * 64, pair)
        self.assertEqual(set(catalog["unresolved"]), {
            "TI-REQ-002", "TI-REQ-002:AC-001", "TI-REQ-002:NC-001", "TI-DES-002", "TI-DES-002:TDD-001",
        })
        self.assertEqual(set(catalog["gap_actions"].values()), {"COMPLETE_DESIGN"})

        # A requirement stays covered if it also has a ready design.
        alternate = design.replace(b"reqs=TI-REQ-001 status=ready", b"reqs=TI-REQ-001,TI-REQ-002 status=ready")
        alternate = alternate.replace(b"- TI-REQ-001\n", b"- TI-REQ-001\n- TI-REQ-002\n")
        with_alternate = intake.inspect_pair_bytes(requirements, alternate)
        self.assertEqual(set(intake.dispatch_catalog(inventory, review, "a" * 64, with_alternate)["unresolved"]),
                         {"TI-DES-002", "TI-DES-002:TDD-001"})

        revised = requirements.replace(b"TI-REQ-001 status=active", b"TI-REQ-001 status=superseded")
        pair = intake.inspect_pair_bytes(revised, design)
        retired = intake.dispatch_catalog(inventory, review, "a" * 64, pair)
        self.assertEqual(retired["gap_actions"]["TI-DES-001"], "RECONCILE_REQUIREMENTS")
        self.assertNotIn("TI-REQ-001", retired["gap_actions"])

        review["objective_scope"] = {"mode": "maintenance", "authority_ref": "user/formatting",
                                     "objective_sha256": "a" * 64}
        self.assertEqual(intake.dispatch_catalog(inventory, review, "a" * 64, pair)["unresolved"], [])
        review["objective_scope"] = None
        with self.assertRaisesRegex(ValueError, "invalid authorized objective scope"):
            intake.validate_review(inventory, review, pair)

    def test_candidate_rechecks_readiness_for_each_selected_criterion(self):
        root = self.target
        docs = self.write_two_feature_design()
        path = Path(intake.__file__).resolve().parents[2] / "implement/assets/hooks/objective_acceptance.py"
        spec = importlib.util.spec_from_file_location("acceptance_test_owner", path)
        owner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(owner)
        design = docs / "design.md"
        design.write_bytes(design.read_bytes().replace(b"reqs=REQ-002 status=ready", b"reqs=REQ-002 status=stale"))
        git = ["git", "-C", str(root), "-c", "core.hooksPath=/dev/null", "-c", "user.name=Fixture",
               "-c", "user.email=fixture@example.invalid"]
        subprocess.run([*git, "init", "--template=", "-q"], check=True)
        subprocess.run([*git, "add", "docs"], check=True)
        subprocess.run([*git, "commit", "--no-gpg-sign", "-qm", "Record design"], check=True)
        packet = {"scope": ".", "candidate": subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()}
        pair = intake.inspect_pair_bytes((docs / "requirements.md").read_bytes(), design.read_bytes())
        objective = "a" * 64
        for kind, key, check in (("design", "FEAT-001", "TDD-001"), ("design", "FEAT-002", "TDD-001"),
                                 ("requirements", "REQ-002", "AC-001")):
            criterion = f"{key}:{check}"
            record = next(r for r in pair[kind]["records"] if r["id"] == key)
            catalog = {
                "objective_sha256": objective,
                "specification": {doc: pair[doc]["file_sha256"] for doc in ("requirements", "design")},
                "unresolved": [],
                "scope": {"mode": "selected", "objective_sha256": objective,
                          "authority_ref": "fixture/request", "records": [criterion]},
                "criteria": [{"id": criterion, "definition_sha256": record["criteria"][criterion]}],
            }
            with self.subTest(criterion=criterion):
                if key == "FEAT-001":
                    owner.check_candidate(root, packet, catalog)
                else:
                    with self.assertRaisesRegex(ValueError, key + " has unresolved canonical coverage"):
                        owner.check_candidate(root, packet, catalog)

        pins = {check: pin for kind in ("requirements", "design") for r in pair[kind]["records"]
                for check, pin in {**r["criteria"], r["id"]: r["contract_sha256"]}.items()}
        catalog.update(scope={"mode": "design", "source_root": "docs"}, criteria=[{"id": k, "definition_sha256": v} for k, v in pins.items()],
                       source_inventory={"root": "docs", "paths": ["design.md", "requirements.md"]})
        (docs / "new-contract.md").write_text("A newly supplied design decision.")
        subprocess.run([*git, "add", "docs"], check=True)
        subprocess.run([*git, "commit", "--no-gpg-sign", "-qm", "New design input"], check=True)
        packet["candidate"] = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        with self.assertRaisesRegex(ValueError, "new-contract.md"):
            owner.check_candidate(root, packet, catalog)

    def test_inventory_survives_partial_plan_and_selected_criterion_preserves_scope(self):
        docs = self.write_two_feature_design()
        inventory, review = fixture()
        def index():
            return intake.inspect_pair_bytes((docs / "requirements.md").read_bytes(), (docs / "design.md").read_bytes())
        def pins():
            result = intake.dispatch_catalog(inventory, review, "a" * 64, index())
            return {c["id"]: c["definition_sha256"] for c in result["criteria"]}
        whole = pins()
        self.assertIn("FEAT-002", whole)
        feature = intake.objective_index(index(), ["FEAT-001"])
        self.assertIn("REQ-001:NC-001", feature["REQ-001"]["checks"])
        self.assertNotIn("REQ-002", feature)
        retired = index()
        retired["requirements"]["records"][1]["status"] = "superseded"
        self.assertEqual(set(intake.objective_index(retired, ["REQ-001", "REQ-002:AC-001"])), {"REQ-001"})
        self.assertEqual(intake.objective_index(retired, ["REQ-002:AC-001"]), {})
        self.assertIn("REQ-002:AC-001", whole)
        review["items"][0]["requirements"] = ["REQ-002"]
        with self.assertRaisesRegex(ValueError, "do not cover item requirements"):
            pins()
        review["items"][0]["requirements"] = ["REQ-001"]
        text = (docs / "design.md").read_text()
        (docs / "design.md").write_text(text.replace("#### Implementation Evidence\n\n", "#### Implementation Evidence\n\nExtra receipt.\n\n"))
        self.assertEqual(pins(), whole)
        (docs / "design.md").write_text(text.replace("Write a count footer in count.txt.", "Write a verified count footer."))
        changed = pins()
        self.assertNotEqual(changed["FEAT-002"], whole["FEAT-002"])
        self.assertEqual(changed["FEAT-001"], whole["FEAT-001"])
        review["objective_scope"] = {"mode": "selected", "authority_ref": "accepted/request",
                                     "objective_sha256": "a" * 64, "records": ["REQ-001:AC-001"]}
        self.assertEqual(set(pins()), {"REQ-001:AC-001", "ITEM-001"})
        narrow = pins()
        reqfile = docs / "requirements.md"
        reqfile.write_text(reqfile.read_text().replace("NC-001: Preserve unrelated files.",
                                                       "NC-001: Preserve all non-target files."))
        self.assertEqual(pins(), narrow)
        record = index()["design"]["records"][0]
        start, end = record["lines"]
        lines = (docs / "design.md").read_text().splitlines()
        self.assertIn("<!-- FEATURE: FEAT-001 ", lines[start - 1])
        self.assertEqual(lines[end - 1], "<!-- /FEATURE: FEAT-001 -->")
        file = Path(intake.snapshot(docs, self.target)["snapshot"])
        self.addCleanup(shutil.rmtree, file.parent)
        selected = intake.scoped_records(file, {"FEAT-002"})
        self.assertEqual(set(selected), {"FEAT-002"})
        self.assertIn("verified count footer", selected["FEAT-002"]["text"])
        index_file = file.parent / "canonical/index.json"
        index_file.unlink()
        self.assertEqual(intake.scoped_records(file, {"FEAT-002"}), selected)
        index_file.write_text("{}")
        with self.assertRaisesRegex(ValueError, "index changed"):
            intake.scoped_records(file, {"FEAT-002"})

    def test_inline_intent_uses_a_pair_only_for_durable_behavior(self):
        inventory, review = fixture()
        durable = intake.dispatch_catalog(inventory, review, "a" * 64)
        self.assertEqual(durable["unresolved"], ["specification.pair"])
        review["objective_scope"] = {"mode": "maintenance", "authority_ref": "user/formatting",
                                     "objective_sha256": "a" * 64}
        bounded = intake.dispatch_catalog(inventory, review, "a" * 64)
        self.assertEqual(bounded["unresolved"], [])
        self.assertEqual([c["id"] for c in bounded["criteria"]], ["ITEM-001"])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        self.target = self.root / "target"
        self.target.mkdir()
        self.env = mock.patch.dict(os.environ, {"CODEX_HOME": str(self.root / "home")})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_snapshot_preserves_sources_and_records_exclusions(self):
        (self.source / "draft.md").write_text("# Behavior\nCreate projects.\n")
        (self.source / "diagram.unknown").write_text("unreadable format")
        (self.source / ".env").write_text("not for extraction")
        generated = self.source / "docs/contracts/design-extractions"
        generated.mkdir(parents=True)
        (generated / "old.md").write_text("old output")
        before = (self.source / "draft.md").read_bytes()
        result = intake.snapshot(self.source, self.target)
        snapshot = Path(result["snapshot"])
        self.addCleanup(shutil.rmtree, snapshot.parent)
        value = json.loads(snapshot.read_bytes())
        self.assertEqual(result["source_count"], 1)
        self.assertEqual(result["omission_count"], 3)
        self.assertEqual((snapshot.parent / "sources/draft.md").read_bytes(), before)
        self.assertEqual((self.source / "draft.md").read_bytes(), before)
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertFalse((snapshot.parent / "sources/.env").exists())
        self.assertEqual(
            intake.canonical_digest(value["sources"]), value["snapshot_sha256"]
        )

    def test_shared_evidence_and_stable_revision(self):
        inventory, review = fixture()
        second = copy.deepcopy(review["items"][0])
        second.update(id="ITEM-002", kind="design")
        review["items"].append(second)
        review["roadmap"]["phases"][0]["exit_criteria"].append("ITEM-002")
        review["roadmap"]["slices"][0]["criteria"].append("ITEM-002")
        result = intake.validate_review(inventory, review)
        self.assertEqual(result["items_reviewed"], 2)
        self.assertEqual(result, intake.validate_review(inventory, review))

    def test_dispatch_catalog_preserves_criteria_across_roadmap_and_evidence_updates(self):
        inventory, review = fixture()
        first = intake.dispatch_catalog(inventory, review, "a" * 64)
        review["roadmap"]["mode"] = "supplied"
        review["evidence"][0]["checked_at"] = "2026-12-21"
        updated = intake.dispatch_catalog(inventory, review, "a" * 64)
        self.assertEqual(first["criteria"], updated["criteria"])
        self.assertNotEqual(first["review_sha256"], updated["review_sha256"])
        review["items"][0]["validation"] = "Verify an additional observable outcome"
        self.assertNotEqual(updated["criteria"], intake.dispatch_catalog(inventory, review, "a" * 64)["criteria"])
        review["source_reviews"].clear()
        with self.assertRaisesRegex(ValueError, "every discovered source"):
            intake.dispatch_catalog(inventory, review, "a" * 64)

    def test_dispatch_can_plan_from_raw_requirements(self):
        inventory, review = fixture()
        item = review["items"][0]
        del review["roadmap"]
        del item["requirements"]
        del item["features"]
        first = intake.dispatch_catalog(inventory, review, "a" * 64)
        self.assertEqual([c["id"] for c in first["criteria"]], ["ITEM-001", "specification.pair"])
        self.assertEqual(first, intake.dispatch_catalog(inventory, review, "a" * 64))
        with self.assertRaisesRegex(ValueError, "canonical item mappings"):
            intake.validate_review(inventory, review)
        item.update(requirements=["REQ-001"], features=["FEAT-001"])
        with self.assertRaisesRegex(ValueError, "missing roadmap"):
            intake.validate_review(inventory, review)
        with self.assertRaisesRegex(ValueError, "excluded from the dispatch review"):
            review["source_reviews"]["draft.md"]["disposition"] = "excluded"
            intake.dispatch_catalog(inventory, review, "a" * 64)

    def test_dispatch_omission_requires_a_scope_reference_or_an_open_finding(self):
        inventory, review = fixture()
        inventory["sources"].append({"path": "examples/sample.bin", "status": "unsupported"})
        inventory["snapshot_sha256"] = intake.canonical_digest(inventory["sources"])
        review["snapshot_sha256"] = inventory["snapshot_sha256"]
        omission = {"disposition": "excluded", "reason": "Example snapshot outside the assigned API work."}
        review["source_reviews"]["examples/sample.bin"] = omission
        with self.assertRaisesRegex(ValueError, "end-of-run finding"):
            intake.dispatch_catalog(inventory, review, "a" * 64)
        omission["outside_objective_ref"] = "accepted scope, API section, examples excluded"
        self.assertEqual(len(intake.dispatch_catalog(inventory, review, "a" * 64)["criteria"]), 2)
        with self.assertRaisesRegex(ValueError, "end-of-run finding"):
            intake.validate_review(inventory, review)
        omission["disposition"] = "unreadable"
        with self.assertRaisesRegex(ValueError, "end-of-run finding"):
            intake.dispatch_catalog(inventory, review, "a" * 64)
        review["findings"] = [{
            "id": "GAP-001", "kind": "coverage", "status": "review-required",
            "items": [], "sources": ["examples/sample.bin"],
            "locators": [{"path": "examples/sample.bin", "locator": "entire file"}],
            "description": "Normative example cannot be inspected.",
            "research_summary": "The bound document refers to this example.",
            "next_action": "Request a readable revision of the normative example.",
        }]
        catalog = intake.dispatch_catalog(inventory, review, "a" * 64)
        self.assertEqual([c["id"] for c in catalog["criteria"]], ["GAP-001", "ITEM-001", "specification.pair"])
        review["items"] = []
        del review["roadmap"]
        review["source_reviews"]["draft.md"]["disposition"] = "context"
        catalog = intake.dispatch_catalog(inventory, review, "a" * 64)
        self.assertEqual([c["id"] for c in catalog["criteria"]], ["GAP-001", "specification.pair"])

    def test_equivalent_raw_and_sliced_designs_review_the_same_obligations(self):
        docs = self.target / "docs"
        docs.mkdir()
        source = docs / "draft.md"
        ids = ["CREATE", "LIST"]

        def project(text, roadmap):
            source.write_text(text)
            captured = Path(intake.snapshot(docs, self.target)["snapshot"])
            self.addCleanup(shutil.rmtree, captured.parent)
            inventory = intake.verify_snapshot(captured)
            _, review = fixture()
            review["snapshot_sha256"] = inventory["snapshot_sha256"]
            original = review["items"].pop()
            for key in ids:
                item = copy.deepcopy(original)
                item.update(id=key, summary=key.title() + " projects",
                            validation="Verify " + key.lower() + " result",
                            sources=[{"path": "draft.md", "locator": key}])
                review["items"].append(item)
            review["roadmap"] = roadmap
            return intake.dispatch_catalog(inventory, review, "a" * 64)

        raw = project("Operators can CREATE projects and LIST their projects.\n", None)
        sliced = project("# Directory\nSlice 1: CREATE projects.\nSlice 2: LIST created projects.\n", {
            "mode": "supplied", "rationale": "The supplied design orders the two operations.",
            "phases": [{"id": "directory", "depends_on": [], "exit_criteria": ids}],
            "slices": [
                {"id": "add", "phase": "directory", "depends_on": [], "criteria": ["CREATE"]},
                {"id": "index", "phase": "directory", "depends_on": ["add"], "criteria": ["LIST"]},
            ],
        })
        self.assertNotEqual(raw["snapshot_sha256"], sliced["snapshot_sha256"])
        self.assertEqual([row["id"] for row in raw["criteria"]], [*ids, "specification.pair"])
        self.assertEqual([row["id"] for row in sliced["criteria"]], [*ids, "specification.pair"])

    def test_conflicting_sources_hold_the_affected_criteria_and_preserve_independent_work(self):
        docs = self.target / "docs"
        docs.mkdir()
        (docs / "draft.md").write_text("# Behavior\nCreate projects. Retain records for 7 days.\n")
        (docs / "contract.md").write_text("# Contract\nRetain records for 30 days. Prune all expired records.\n")
        captured = Path(intake.snapshot(docs, self.target)["snapshot"])
        self.addCleanup(shutil.rmtree, captured.parent)
        inventory = intake.verify_snapshot(captured)
        _, review = fixture()
        review["snapshot_sha256"] = inventory["snapshot_sha256"]
        del review["roadmap"]
        review["source_reviews"]["contract.md"] = {"disposition": "reviewed", "reason": "Reviewed retention limits."}
        for key, summary in (("RETENTION", "Select retention period"), ("PRUNE", "Prune expired records")):
            row = copy.deepcopy(review["items"][0])
            row.update(id=key, status="review-required", summary=summary, validation="Check selected expiry",
                       evidence=[], sources=[{"path": "draft.md", "locator": "#Behavior, 7 days"},
                                             {"path": "contract.md", "locator": "#Contract, 30 days"}])
            review["items"].append(row)
        review["findings"] = [{
            "id": "GAP-001", "kind": "decision", "status": "review-required",
            "items": ["RETENTION", "PRUNE"], "sources": ["draft.md", "contract.md"],
            "description": "Two source durations conflict and expiry depends on the choice.",
            "research_summary": "Both documents apply with equal authority.",
            "next_action": "Obtain the documented retention decision.",
        }]
        result = intake.validate_review(inventory, review, for_dispatch=True)
        self.assertEqual((result["status"], result["supported_items"]), ("review-required", 1))
        criteria = intake.dispatch_catalog(inventory, review, "a" * 64)["criteria"]
        self.assertEqual({r["id"] for r in criteria}, {"GAP-001", "RETENTION", "PRUNE", "ITEM-001", "specification.pair"})
        for row in review["items"][1:]:
            row.update(status="supported", evidence=["EV-001"])
            with self.assertRaisesRegex(ValueError, "contradicts supported item"):
                intake.dispatch_catalog(inventory, review, "a" * 64)
            row.update(status="review-required", evidence=[])

    def test_dispatch_marks_only_changed_sources_and_transitive_dependents_stale(self):
        inventory, review = fixture()
        # A separate API criterion in the same phase can proceed independently.
        # A slice dependency and then a phase barrier carry the changed input.
        for name in ("independent", "dependent", "release"):
            path = name + ".md"
            inventory["sources"].append({"path": path, "status": "source", "sha256": "b" * 64})
            review["source_reviews"][path] = {"disposition": "reviewed", "reason": "Mapped acceptance."}
            item = copy.deepcopy(review["items"][0])
            item.update(id=name, sources=[{"path": path, "locator": "#outcome"}])
            review["items"].append(item)
        phases, slices = review["roadmap"]["phases"], review["roadmap"]["slices"]
        phases[0]["exit_criteria"].append("independent")
        phases.extend([
            {"id": "compatibility", "depends_on": [], "exit_criteria": ["dependent"]},
            {"id": "delivery", "depends_on": ["compatibility"], "exit_criteria": ["release"]},
        ])
        slices.extend([
            {"id": "other", "phase": "Core", "depends_on": [], "criteria": ["independent"]},
            {"id": "adapt", "phase": "compatibility", "depends_on": ["SLICE-001"], "criteria": ["dependent"]},
            {"id": "ship", "phase": "delivery", "depends_on": [], "criteria": ["release"]},
        ])

        def definitions():
            inventory["snapshot_sha256"] = intake.canonical_digest(inventory["sources"])
            review["snapshot_sha256"] = inventory["snapshot_sha256"]
            catalog = intake.dispatch_catalog(inventory, review, "a" * 64)
            return {row["id"]: row["definition_sha256"] for row in catalog["criteria"]}

        before = definitions()
        inventory["sources"][0]["sha256"] = "c" * 64
        after = definitions()
        self.assertEqual({key for key in before if before[key] != after[key]},
                         {"ITEM-001", "dependent", "release"})
        slices[2]["depends_on"].clear()
        independent = definitions()
        self.assertEqual({key for key in after if after[key] != independent[key]}, {"dependent", "release"})

    def test_dispatch_cli_compares_nested_sources_on_resume(self):
        docs = self.target / "docs"
        nested = docs / "api"
        nested.mkdir(parents=True)
        (docs / "draft.md").write_text("# Behavior\nCreate projects.\n")
        endpoint = nested / "create.md"
        endpoint.write_text("# Create\nReturn project ID.\n")

        def run(*args, check=True):
            return subprocess.run(
                [sys.executable, "-B", str(intake.__file__), *map(str, args)],
                check=check, capture_output=True, text=True,
            )

        def capture():
            result = json.loads(run("snapshot", "--project-root", self.target).stdout)
            path = Path(result["snapshot"])
            self.addCleanup(shutil.rmtree, path.parent)
            return path

        review_path = self.root / "review.json"
        def project(snapshot, check=True):
            return run("dispatch-catalog", "--snapshot", snapshot, "--review", review_path,
                       "--objective-sha256", "a" * 64, check=check)

        before = capture()
        _, review = fixture()
        review["snapshot_sha256"] = intake.verify_snapshot(before)["snapshot_sha256"]
        review["source_reviews"]["api/create.md"] = {"disposition": "reviewed", "reason": "Return contract."}
        review["items"][0]["sources"].append({"path": "api/create.md", "locator": "#create"})
        review_path.write_text(json.dumps(review))
        first = json.loads(project(before).stdout)
        self.assertEqual(first, json.loads(project(capture()).stdout))
        endpoint.write_text("# Create\nReturn project ID and name.\n")
        changed = capture()
        self.assertNotEqual(project(changed, check=False).returncode, 0)
        review["snapshot_sha256"] = intake.verify_snapshot(changed)["snapshot_sha256"]
        review["items"][0]["validation"] = "Confirm ID and name in create response"
        review_path.write_text(json.dumps(review))
        second = json.loads(project(changed).stdout)
        self.assertEqual(first["criteria"][0]["id"], second["criteria"][0]["id"])
        self.assertNotEqual(first["criteria"], second["criteria"])
        endpoint.unlink()
        removed = capture()
        self.assertNotEqual(project(removed, check=False).returncode, 0)
        review["snapshot_sha256"] = intake.verify_snapshot(removed)["snapshot_sha256"]
        del review["source_reviews"]["api/create.md"]
        review_path.write_text(json.dumps(review))
        invalid = project(removed, check=False)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("source locator is invalid", invalid.stdout)

    def test_invalid_inventory_rejected_before_review(self):
        for value in (
            [],
            {},
            {"schema": "design/source-inventory-v1", "sources": [None]},
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                intake.validate_review(value, {})
        inventory, review = fixture()
        inventory["sources"].append(copy.deepcopy(inventory["sources"][0]))
        inventory["snapshot_sha256"] = intake.canonical_digest(inventory["sources"])
        with self.assertRaisesRegex(ValueError, "uniqueness"):
            intake.validate_review(inventory, review)

    def test_failed_capture_cleans_owned_scratch(self):
        scratch = self.root / "scratch"
        scratch.mkdir()
        with mock.patch.object(intake.tempfile, "mkdtemp", return_value=str(scratch)):
            with mock.patch.object(
                intake, "_capture_snapshot", side_effect=ValueError("changed")
            ):
                with self.assertRaisesRegex(ValueError, "changed"):
                    intake.snapshot(self.source, self.target)
        self.assertFalse(scratch.exists())

    def test_coverage_gaps_rejected(self):
        for change in ("evidence", "source", "roadmap", "locator"):
            with self.subTest(change=change):
                inventory, review = fixture()
                if change == "evidence":
                    review["items"][0]["evidence"] = []
                if change == "source":
                    review["source_reviews"] = {}
                if change == "roadmap":
                    review["roadmap"]["slices"][0]["criteria"] = []
                if change == "locator":
                    review["items"][0]["sources"][0]["locator"] = ""
                with self.assertRaises(ValueError):
                    intake.validate_review(inventory, review)

    def test_unresolved_findings_do_not_claim_readiness(self):
        inventory, review = fixture()
        review["items"][0]["status"] = "review-required"
        review["items"][0]["evidence"] = []
        with self.assertRaises(ValueError):
            intake.validate_review(inventory, review)
        review["findings"] = [
            {
                "id": "GAP-001",
                "kind": "decision",
                "status": "review-required",
                "items": ["ITEM-001"],
                "sources": ["draft.md"],
                "description": "Contradictory limit",
                "research_summary": "Original sources do not settle product intent.",
                "next_action": "Choose the limit.",
            }
        ]
        self.assertEqual(
            intake.validate_review(inventory, review)["status"], "review-required"
        )
        review["items"][0]["status"] = "supported"
        review["items"][0]["evidence"] = ["EV-001"]
        with self.assertRaises(ValueError):
            intake.validate_review(inventory, review)

    def test_dependency_cycle_and_future_obligation_omission(self):
        inventory, review = fixture()
        review["roadmap"]["phases"][0]["depends_on"] = ["Core"]
        with self.assertRaisesRegex(ValueError, "cycle"):
            intake.validate_review(inventory, review)
        inventory, review = fixture()
        review["items"].append({**review["items"][0], "id": "ITEM-002"})
        with self.assertRaisesRegex(ValueError, "missing"):
            intake.validate_review(inventory, review)

    def test_progress_uses_wall_time_and_distinguishes_unknown_total(self):
        state, text = intake.progress(None, "inventory", reviewed=2, now=100)
        self.assertIn("total pending", text)
        state, text = intake.progress(
            state, "research", "API", reviewed=3, total=10, findings=1, now=165
        )
        self.assertIn("3/10 items reviewed", text)
        self.assertIn("00:01:05", text)
        state, _ = intake.progress(state, "review", now=175)
        self.assertEqual(sum(state["stage_seconds"].values()), 75)
        with self.assertRaises(ValueError):
            intake.progress(state, "review", now=174)
        with self.assertRaises(ValueError):
            intake.progress(state, "review", reviewed=2, total=1, now=176)
        state, text = intake.progress(state, "review", now=275, resume=True)
        self.assertEqual(sum(state["stage_seconds"].values()), 75)
        self.assertEqual(state["unobserved_seconds"], 100)
        self.assertIn("00:02:55", text)

    def test_source_level_findings_need_locators_and_roadmap_needs_planning_gap(self):
        inventory, review = fixture()
        finding = {
            "id": "GAP-001",
            "kind": "evidence",
            "status": "review-required",
            "items": [],
            "sources": ["draft.md"],
            "description": "An external claim is unconfirmed.",
            "research_summary": "No authoritative evidence was available.",
            "next_action": "Confirm the stated assumption.",
        }
        review["findings"] = [finding]
        with self.assertRaisesRegex(ValueError, "precise original-source locators"):
            intake.validate_review(inventory, review)
        finding["locators"] = [{"path": "draft.md", "locator": "#behavior"}]
        self.assertEqual(
            intake.validate_review(inventory, review)["status"], "review-required"
        )
        review["roadmap"] = None
        with self.assertRaisesRegex(ValueError, "planning finding"):
            intake.validate_review(inventory, review)
        finding["kind"] = "planning"
        self.assertEqual(
            intake.validate_review(inventory, review)["status"], "review-required"
        )
        finding["status"] = "resolved"
        with self.assertRaisesRegex(ValueError, "planning finding"):
            intake.validate_review(inventory, review)

    def test_canonical_mapping_uses_feature_union_and_keeps_readiness_checks(self):
        inventory, review = fixture()
        review["items"][0].update(
            requirements=["REQ-001", "REQ-002"], features=["FEAT-001", "FEAT-002"]
        )
        pair = {
            "requirements": {"records": [{"id": "REQ-001"}, {"id": "REQ-002"}]},
            "design": {
                "records": [
                    {"id": "FEAT-001", "requirements": ["REQ-001"], "status": "ready"},
                    {"id": "FEAT-002", "requirements": ["REQ-002"], "status": "ready"},
                ]
            },
        }
        self.assertEqual(
            intake.validate_review(inventory, review, pair)["status"], "reviewed"
        )
        pair["design"]["records"][1]["requirements"] = []
        with self.assertRaisesRegex(ValueError, "do not cover"):
            intake.validate_review(inventory, review, pair)
        pair["design"]["records"][1]["requirements"] = ["REQ-002"]
        review["items"][0]["status"] = "review-required"
        pair["design"]["records"][0]["status"] = "blocked"
        with self.assertRaisesRegex(ValueError, "ready canonical"):
            intake.validate_review(inventory, review, pair)

    def test_progress_cli_preserves_omitted_fields_and_explicit_unknown_total(self):
        path = self.root / "progress.json"
        script = Path(intake.__file__).resolve()
        command = [sys.executable, "-B", str(script), "progress", "--state", str(path)]
        subprocess.run(
            command
            + [
                "--stage",
                "research",
                "--layer",
                "API",
                "--reviewed",
                "12",
                "--total",
                "40",
                "--findings",
                "2",
            ],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            command + ["--stage", "review", "--resume"], check=True, capture_output=True
        )
        state = json.loads(path.read_text())
        self.assertEqual(
            {k: state[k] for k in ("layer", "reviewed", "total", "findings")},
            {"layer": "API", "reviewed": 12, "total": 40, "findings": 2},
        )
        subprocess.run(
            command + ["--stage", "review", "--unknown-total"],
            check=True,
            capture_output=True,
        )
        state = json.loads(path.read_text())
        self.assertIsNone(state["total"])
        self.assertEqual(state["reviewed"], 12)

    def test_assets_recover_interrupted_atomic_link(self):
        package = self.root / "package"
        (package / "contracts").mkdir(parents=True)
        (package / "contracts/a.md").write_text("contract")
        basis = intake.resolve_target(self.target).basis
        with mock.patch.object(intake.os, "unlink", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                intake.publish_assets(
                    package, self.target, "a" * 64, expected_target_basis=basis
                )
        final = self.target / "docs/contracts/design-extractions" / ("a" * 64) / "a.md"
        self.assertEqual(final.stat().st_nlink, 2)
        intake.publish_assets(
            package, self.target, "a" * 64, expected_target_basis=basis
        )
        self.assertEqual(final.stat().st_nlink, 1)
        self.assertEqual(final.read_text(), "contract")
        self.assertEqual(list(final.parent.glob(".pending-*")), [])
        os.link(final, self.root / "unrelated")
        with self.assertRaisesRegex(ValueError, "unrelated hard link"):
            intake.publish_assets(
                package, self.target, "a" * 64, expected_target_basis=basis
            )

    def test_assets_are_immutable_replayable_and_do_not_publish_specs(self):
        package = self.root / "package"
        (package / "contracts").mkdir(parents=True)
        (package / "reports").mkdir()
        (package / "contracts/a.md").write_text("contract")
        (package / "reports/summary.md").write_text("summary")
        first = intake.publish_assets(
            package,
            self.target,
            "a" * 64,
            expected_target_basis=intake.resolve_target(self.target).basis,
        )
        self.assertEqual(
            first,
            intake.publish_assets(
                package,
                self.target,
                "a" * 64,
                expected_target_basis=intake.resolve_target(self.target).basis,
            ),
        )
        self.assertFalse((self.target / "docs/design.md").exists())
        (package / "contracts/a.md").write_text("changed")
        with self.assertRaises(ValueError):
            intake.publish_assets(
                package,
                self.target,
                "a" * 64,
                expected_target_basis=intake.resolve_target(self.target).basis,
            )
        self.assertEqual(
            (
                self.target / "docs/contracts/design-extractions" / ("a" * 64) / "a.md"
            ).read_text(),
            "contract",
        )

    def test_oversized_asset_package_stops_reading_before_publication(self):
        package = self.root / "package"
        (package / "contracts").mkdir(parents=True)
        for name in ("a.md", "b.md", "c.md"):
            (package / "contracts" / name).write_bytes(b"data")
        basis = intake.resolve_target(self.target).basis
        with mock.patch.object(intake, "MAX_BUNDLE", 6):
            with mock.patch.object(intake, "read_source", wraps=intake.read_source) as read:
                with self.assertRaisesRegex(ValueError, "too large"):
                    intake.publish_assets(
                        package, self.target, "a" * 64, expected_target_basis=basis
                    )
        self.assertEqual(
            [call.args[1] for call in read.call_args_list],
            ["contracts/a.md", "contracts/b.md"],
        )
        self.assertEqual(list(self.target.iterdir()), [])

    def test_unreadable_directory_is_inventory_evidence(self):
        def walk(root, **kwargs):
            kwargs["onerror"](PermissionError(13, "denied", str(root / "restricted")))
            return iter([(str(root), [], [])])

        with mock.patch.object(intake.os, "walk", side_effect=walk):
            self.assertEqual(intake.listing(self.source)[0]["status"], "unreadable")

    def test_failed_read_cannot_be_relabelled_as_safe_exclusion(self):
        inventory, review = fixture()
        inventory["sources"].append({"path": "security.pdf", "status": "unreadable"})
        inventory["snapshot_sha256"] = intake.canonical_digest(inventory["sources"])
        review["snapshot_sha256"] = inventory["snapshot_sha256"]
        review["source_reviews"]["security.pdf"] = {
            "disposition": "excluded",
            "reason": "Could not read security.",
        }
        with self.assertRaisesRegex(ValueError, "end-of-run finding"):
            intake.validate_review(inventory, review)
        review["findings"] = [
            {
                "id": "GAP-001",
                "kind": "coverage",
                "status": "review-required",
                "items": [],
                "sources": ["security.pdf"],
                "locators": [
                    {
                        "path": "security.pdf",
                        "locator": "Whole file; unreadable, page unknown.",
                    }
                ],
                "description": "Security requirements could not be read.",
                "research_summary": "File access failed; contents remain unreviewed.",
                "next_action": "Provide a readable source revision.",
            }
        ]
        self.assertEqual(
            intake.validate_review(inventory, review)["status"], "review-required"
        )

    def test_nested_generated_output_is_excluded(self):
        generated = self.source / "project/docs/reports/design-extractions/old"
        generated.mkdir(parents=True)
        (generated / "report.md").write_text("old report")
        rows = intake.listing(self.source)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "excluded")

    def test_cli_snapshot_review_assets_and_pair_publication(self):
        source_body = "# Behavior\nCreate projects.\n"
        docs = self.target / "docs"
        docs.mkdir()
        (docs / "draft.md").write_text(source_body)
        script = Path(intake.__file__)

        def run(*arguments):
            result = subprocess.run(
                [sys.executable, "-B", str(script), *map(str, arguments)],
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(result.stdout)

        captured = run("snapshot", "--project-root", self.target)
        snapshot = Path(captured["snapshot"])
        self.addCleanup(shutil.rmtree, snapshot.parent)
        inventory = json.loads(snapshot.read_text())
        _, review = fixture()
        review["snapshot_sha256"] = inventory["snapshot_sha256"]
        review_path = self.root / "review.json"
        review_path.write_text(json.dumps(review))
        from project_specs_lib.contracts import canonical_document
        from test_project_specs_transaction import REQUIREMENTS, DESIGN

        requirements = self.root / "requirements.md"
        design = self.root / "design.md"
        requirements.write_bytes(canonical_document("requirements", REQUIREMENTS, prefix=b"Team-owned introduction.\n"))
        design.write_bytes(canonical_document("design", DESIGN))
        result = run(
            "validate-review",
            "--snapshot",
            snapshot,
            "--review",
            review_path,
            "--requirements-candidate",
            requirements,
            "--design-candidate",
            design,
            "--compare-project",
            self.target,
        )
        self.assertEqual(result["canonical_pair_action"], "prepare-owner-publication")
        package = self.root / "package"
        (package / "contracts").mkdir(parents=True)
        (package / "reports").mkdir()
        (package / "contracts/draft.md").write_text(source_body)
        (package / "reports/review.json").write_text(json.dumps(review))
        assets = run(
            "publish-assets",
            "--package",
            package,
            "--project-root",
            self.target,
            "--revision",
            result["revision"],
            "--snapshot",
            snapshot,
            "--review",
            review_path,
        )
        self.assertEqual(assets["canonical_pair"], "not-published-by-this-helper")
        owner = intake.CATALOG / "maintain-project-specs/scripts/project_specs.py"
        output = subprocess.run(
            [
                sys.executable,
                "-B",
                str(owner),
                "publish",
                "--project-root",
                str(self.target),
                "--requirements-candidate",
                str(requirements),
                "--design-candidate",
                str(design),
                "--expected-filesystem-basis",
                inventory["target_basis"],
                "--expected-requirements-sha256",
                "absent",
                "--expected-design-sha256",
                "absent",
                "--operation-id",
                "extraction-e2e",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(output.stdout)["contract_status"], "current")
        self.assertFalse((self.target / ".git").exists())
        self.assertEqual((docs / "draft.md").read_text(), source_body)
        self.assertEqual({p.name for p in self.target.iterdir()}, {"docs"})

        # Repeat the ordinary intake on the very project that received the
        # pair. Its own published files are now visible and need a disposition.
        (docs / "illustration.bin").write_bytes(b"illustration")
        resumed = Path(run("snapshot", "--project-root", self.target)["snapshot"])
        self.addCleanup(shutil.rmtree, resumed.parent)
        second = intake.verify_snapshot(resumed)
        self.assertNotEqual(second["snapshot_sha256"], inventory["snapshot_sha256"])
        self.assertEqual({row["path"] for row in second["sources"]}, {
            "draft.md", "requirements.md", "design.md", "illustration.bin",
            "contracts/design-extractions", "reports/design-extractions",
        })
        review["snapshot_sha256"] = second["snapshot_sha256"]
        for row in second["sources"]:
            if row["path"] != "draft.md":
                review["source_reviews"][row["path"]] = (
                    {"disposition": "context", "reason": "Previously published canonical mapping."}
                    if row["status"] == "source" else
                    {"disposition": "excluded", "reason": "Generated review archive."}
                )
        del review["roadmap"]
        review["source_reviews"]["illustration.bin"] = {
            "disposition": "excluded", "reason": "Decorative illustration",
            "outside_objective_ref": "draft.md#behavior",
        }
        review_path.write_text(json.dumps(review))
        paths = [docs / "requirements.md", docs / "design.md", docs / "draft.md"]
        before = [(p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns) for p in paths]
        # An equivalent candidate with different line endings exercises the
        # owner's normalized managed digest rather than byte equality.
        requirements.write_bytes(requirements.read_bytes().replace(b"\n", b"\r\n"))
        again = run("validate-review", "--snapshot", resumed, "--review", review_path,
                    "--requirements-candidate", requirements, "--design-candidate", design,
                    "--compare-project", self.target)
        self.assertEqual(again["canonical_pair_action"], "retain-current-pair")
        self.assertEqual(before, [(p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns) for p in paths])
        self.assertIn(b"Team-owned introduction.", paths[0].read_bytes())
        del review["items"][0]["requirements"]
        review_path.write_text(json.dumps(review))
        with self.assertRaises(subprocess.CalledProcessError) as invalid:
            run("validate-review", "--snapshot", resumed, "--review", review_path,
                "--requirements-candidate", requirements, "--design-candidate", design,
                "--compare-project", self.target)
        self.assertIn("need canonical mappings", invalid.exception.stdout)
        state = snapshot.parent / "progress.json"
        self.assertIn(
            "total pending",
            run("progress", "--state", state, "--stage", "inventory")["display"],
        )
        self.assertIn(
            "1/1",
            run(
                "progress",
                "--state",
                state,
                "--stage",
                "publication",
                "--reviewed",
                "1",
                "--total",
                "1",
            )["display"],
        )

    def test_canonical_candidate_must_not_mark_gap_ready(self):
        inventory, review = fixture()
        review["items"][0]["status"] = "review-required"
        review["findings"] = [
            {
                "id": "GAP-001",
                "kind": "decision",
                "status": "review-required",
                "items": ["ITEM-001"],
                "sources": ["draft.md"],
                "description": "Unknown decision",
                "research_summary": "Evidence exhausted",
                "next_action": "Review source intent",
            }
        ]
        pair = {
            "requirements": {"records": [{"id": "REQ-001"}]},
            "design": {
                "records": [
                    {"id": "FEAT-001", "requirements": ["REQ-001"], "status": "ready"}
                ]
            },
        }
        with self.assertRaisesRegex(ValueError, "ready canonical"):
            intake.validate_review(inventory, review, pair)

    def test_asset_target_cannot_rebind_after_snapshot(self):
        expected = intake.resolve_target(self.target).basis
        self.target.rename(self.root / "old-target")
        self.target.mkdir()
        with self.assertRaisesRegex(ValueError, "identity"):
            intake.publish_assets(
                self.root, self.target, "a" * 64, expected_target_basis=expected
            )
        self.assertEqual(list(self.target.iterdir()), [])

    def test_asset_symlink_cannot_escape(self):
        package = self.root / "package"
        (package / "contracts").mkdir(parents=True)
        (package / "contracts/a.md").write_text("contract")
        outside = self.root / "outside"
        outside.mkdir()
        (self.target / "docs").symlink_to(outside, target_is_directory=True)
        with self.assertRaises((OSError, intake.ProjectSpecError)):
            intake.publish_assets(
                package, self.target, "b" * 64, expected_target_basis="b" * 64
            )
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
