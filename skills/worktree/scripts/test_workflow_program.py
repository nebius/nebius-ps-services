"""Large portable inputs, phased ordering and bounded task scheduling."""

import copy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest import mock

from workflow_program import validate_definition
from workflow_state import WorkflowError
from workflow_execution import (
    TaskPlan,
    WriteClaim,
    build_dependency_waves,
    ExecutionError,
)
from project_specs_lib.source_bundle import validate_bundle, ProjectSpecError
from test_workflow_execution import REQUIREMENTS, DESIGN


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name).resolve()
        (self.project / "docs/contracts").mkdir(parents=True)
        (self.project / "docs/requirements.md").write_text(REQUIREMENTS)
        (self.project / "docs/design.md").write_text(DESIGN)
        body = json.dumps([{"id": f"AC-{i:04d}"} for i in range(601)]).encode()
        (self.project / "docs/contracts/acceptance.json").write_bytes(body)
        self.ids = [f"AC-{i:04d}" for i in range(601)]
        self.coverage = [
            {
                "source_id": i,
                "kind": "acceptance",
                "disposition": "required",
                "requirements": ["REQ-001"],
                "features": ["FEAT-001"],
                "reason": "Required behavior",
            }
            for i in self.ids
        ]
        self.manifest = {
            "schema": "maintain-project-specs/source-bundle-v2",
            "conflicts": [],
            "planning": None,
            "sources": [
                {
                    "path": "docs/contracts/acceptance.json",
                    "sha256": hashlib.sha256(body).hexdigest(),
                    "authority": "normative",
                    "role": "acceptance",
                    "ids": self.ids,
                    "references": [],
                    "id_field": "id",
                }
            ],
            "coverage": self.coverage,
        }

    def validate(self):
        raw = json.dumps(self.manifest).encode()
        (self.project / "docs/contracts/manifest.json").write_bytes(raw)
        return validate_bundle(
            self.project,
            "docs/contracts/manifest.json",
            hashlib.sha256(raw).hexdigest(),
        )

    def test_large_package_has_complete_canonical_coverage(self):
        self.assertEqual(self.validate()["obligation_count"], 601)

    def report_source(self, path="docs/reports/provenance.json"):
        report = self.project / path
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text('{"design_sha256": "reviewed-source-digest"}\n')
        entry = {
            "path": path,
            "sha256": hashlib.sha256(report.read_bytes()).hexdigest(),
            "authority": "informative", "role": "context", "ids": [],
            "references": [], "id_field": None,
        }
        self.manifest["sources"].append(entry)
        return report, entry

    def test_public_document_report_is_digest_bound_without_obligations(self):
        report, entry = self.report_source()
        bundle = self.validate()
        self.assertIn(entry["path"], bundle["paths"])
        self.assertEqual(bundle["obligation_count"], 601)
        report.write_text('{"design_sha256": "changed"}\n')
        with self.assertRaises(ProjectSpecError):
            self.validate()

    def test_report_exception_cannot_admit_normative_or_other_sources(self):
        _, entry = self.report_source()
        for update in ({"authority": "normative"}, {"role": "contract"},
                       {"ids": ["AC-0000"]}, {"id_field": "id"}):
            with self.subTest(update=update):
                original = entry.copy()
                entry.update(update)
                with self.assertRaises(ProjectSpecError):
                    self.validate()
                entry.clear()
                entry.update(original)
        self.manifest["sources"].pop()
        self.report_source("src/provenance.json")
        with self.assertRaises(ProjectSpecError):
            self.validate()

    def test_missing_catalog_id_is_not_compressed_away(self):
        self.manifest["sources"][0]["ids"] = self.ids[:-1]
        with self.assertRaises(ProjectSpecError):
            self.validate()

    def test_cannot_opt_out_of_catalog_extraction(self):
        self.manifest["sources"][0]["id_field"] = None
        with self.assertRaises(ProjectSpecError):
            self.validate()

    def scoped_catalog(self, body=None):
        body = body or {"profiles": [{"id": "runner"}], "workloads": [{"id": "runner"}]}
        raw = json.dumps(body).encode()
        (self.project / "docs/contracts/acceptance.json").write_bytes(raw)
        self.manifest["sources"][0].update(
            sha256=hashlib.sha256(raw).hexdigest(),
            ids=["Profile:runner", "Workload:runner"],
            id_field={"name": "id", "scopes": [
                {"pointer": "/profiles", "namespace": "Profile"},
                {"pointer": "/workloads", "namespace": "Workload"},
            ]},
        )
        self.manifest["coverage"] = [
            {**self.coverage[0], "source_id": identity}
            for identity in self.manifest["sources"][0]["ids"]
        ]

    def test_local_identifiers_keep_distinct_complete_obligations(self):
        self.scoped_catalog()
        result = self.validate()
        self.assertEqual(result["obligation_count"], 2)
        self.assertEqual(set(result["obligation_basis"]), {"Profile:runner", "Workload:runner"})
        value = self.program()
        value["phases"] = [{"id": "Core", "depends_on": [],
                            "exit_criteria": ["Profile:runner", "Workload:runner"]}]
        value["slices"][0].update(phase="Core", criteria=["Profile:runner", "Workload:runner"],
                                   regression_criteria=[], implementation_coverage={
                                       "Profile:runner": ["profiles"], "Workload:runner": ["workloads"]})
        self.assertEqual(validate_definition(value, result["coverage"], self.planning(value)), value)

    def definition_catalogs(self, body=None):
        body = body or {
            "$defs": {"Request": {"properties": {"id": {"type": "string"}}}},
            "roles": [{"role_id": "reader"}],
            "profiles": [{"profile_id": "reader", "role_id": "reader"}],
            "evals": [{"id": 1}, {"id": 2}],
        }
        raw = json.dumps(body).encode()
        (self.project / "docs/contracts/acceptance.json").write_bytes(raw)
        self.manifest["sources"][0].update(
            sha256=hashlib.sha256(raw).hexdigest(),
            ids=["Schema:Request", "Role:reader", "Profile:reader", "Eval:1", "Eval:2"],
            id_field={"catalogs": [
                {"pointer": "/$defs", "namespace": "Schema", "kind": "keys", "field": None},
                {"pointer": "/roles", "namespace": "Role", "kind": "field", "field": "role_id"},
                {"pointer": "/profiles", "namespace": "Profile", "kind": "field", "field": "profile_id"},
                {"pointer": "/evals", "namespace": "Eval", "kind": "field", "field": "id"},
            ]},
        )
        self.manifest["coverage"] = [
            {**self.coverage[0], "source_id": identity}
            for identity in self.manifest["sources"][0]["ids"]
        ]

    def test_definition_catalogs_preserve_keys_fields_and_integer_ids(self):
        self.definition_catalogs()
        result = self.validate()
        self.assertEqual(result["obligation_count"], 5)
        self.assertEqual(set(result["obligation_basis"]),
                         {"Schema:Request", "Role:reader", "Profile:reader", "Eval:1", "Eval:2"})

    def test_definition_catalog_selection_cannot_omit_a_member(self):
        for missing in ("Schema:Request", "Role:reader", "Profile:reader", "Eval:2"):
            with self.subTest(missing=missing):
                self.definition_catalogs()
                self.manifest["sources"][0]["ids"].remove(missing)
                with self.assertRaises(ProjectSpecError):
                    self.validate()

    def test_definition_catalogs_reject_invalid_selection(self):
        for mutation in ("empty", "unused", "overlap", "namespace", "kind", "field",
                         "key_field", "array_keys", "object_field", "missing_pointer"):
            with self.subTest(mutation=mutation):
                self.definition_catalogs()
                catalogs = self.manifest["sources"][0]["id_field"]["catalogs"]
                if mutation == "empty":
                    catalogs.clear()
                elif mutation == "unused":
                    catalogs.append({"pointer": "/$defs/Request/properties/id", "namespace": "Empty",
                                     "kind": "field", "field": "absent"})
                elif mutation == "overlap":
                    catalogs.append({"pointer": "", "namespace": "Root", "kind": "keys", "field": None})
                elif mutation == "namespace":
                    catalogs[1]["namespace"] = "Schema"
                elif mutation == "kind":
                    catalogs[1]["kind"] = "recursive"
                elif mutation == "field":
                    catalogs[1]["field"] = "absent"
                elif mutation == "key_field":
                    catalogs[0]["field"] = "id"
                elif mutation == "array_keys":
                    catalogs[1].update(kind="keys", field=None)
                elif mutation == "object_field":
                    catalogs[0].update(kind="field", field="id")
                else:
                    catalogs[0]["pointer"] = "/missing"
                with self.assertRaises(ProjectSpecError):
                    self.validate()

    def test_definition_catalog_rows_and_identifiers_fail_closed(self):
        for bad in (True, False, None, 1.0, -1, {}, [], "bad value", "", "1" * 129, 10 ** 128):
            with self.subTest(bad=bad):
                self.definition_catalogs({"$defs": {"Request": {}}, "roles": [{"role_id": "reader"}],
                                          "profiles": [{"profile_id": "reader"}], "evals": [{"id": bad}]})
                with self.assertRaises(ProjectSpecError):
                    self.validate()
        for rows in ([], [{"missing": 1}], [1], [{"id": 1}, {"id": "1"}],
                     [{"id": 1}, {"id": 1}]):
            with self.subTest(rows=rows):
                self.definition_catalogs({"$defs": {"Request": {}}, "roles": [{"role_id": "reader"}],
                                          "profiles": [{"profile_id": "reader"}], "evals": rows})
                with self.assertRaises(ProjectSpecError):
                    self.validate()

    def test_definition_catalog_key_names_and_pointer_escapes(self):
        self.definition_catalogs({"a/b": {"~key": {"Request": {}}}, "roles": [{"role_id": "reader"}],
                                  "profiles": [{"profile_id": "reader"}], "evals": [{"id": 1}, {"id": 2}]})
        self.manifest["sources"][0]["id_field"]["catalogs"][0]["pointer"] = "/a~1b/~0key"
        self.assertEqual(self.validate()["obligation_count"], 5)

    def test_duplicate_json_members_cannot_hide_definitions(self):
        self.definition_catalogs()
        source = self.manifest["sources"][0]
        path = self.project / source["path"]
        raw = path.read_bytes().replace(b'"Request":', b'"Request": {}, "Request":')
        path.write_bytes(raw)
        source["sha256"] = hashlib.sha256(raw).hexdigest()
        with self.assertRaisesRegex(ProjectSpecError, "duplicate object member"):
            self.validate()

    def test_scopes_cannot_omit_overlap_or_collapse_identifiers(self):
        for mutation in ("omitted", "overlap", "duplicate_namespace", "missing_id", "missing_coverage"):
            with self.subTest(mutation=mutation):
                self.scoped_catalog()
                source = self.manifest["sources"][0]
                scopes = source["id_field"]["scopes"]
                if mutation == "omitted":
                    scopes.pop()
                elif mutation == "overlap":
                    scopes.append({"pointer": "", "namespace": "All"})
                elif mutation == "duplicate_namespace":
                    scopes[1]["namespace"] = "Profile"
                elif mutation == "missing_id":
                    source["ids"].pop()
                else:
                    self.manifest["coverage"].pop()
                with self.assertRaises(ProjectSpecError):
                    self.validate()

    def test_scoped_duplicate_or_nonstring_local_identifier_is_rejected(self):
        for extra in ({"id": "runner"}, {"id": {"type": "string"}}, {"id": "invalid value"}):
            with self.subTest(extra=extra):
                self.scoped_catalog({"profiles": [{"id": "runner"}, extra],
                                     "workloads": [{"id": "runner"}]})
                with self.assertRaises(ProjectSpecError):
                    self.validate()

    def test_scoped_pointer_resolution_is_exact(self):
        self.scoped_catalog({"a/b": {"~1": [{"id": "runner"}]}, "": [{"id": "runner"}]})
        scopes = self.manifest["sources"][0]["id_field"]["scopes"]
        scopes[0]["pointer"] = "/a~1b/~01/0"
        scopes[1]["pointer"] = "/"
        self.assertEqual(self.validate()["obligation_count"], 2)

    def test_invalid_scoped_selectors_fail_closed(self):
        for pointer in (None, 3, "profiles", "#/profiles", "/profiles/~2", "/profiles/00",
                        "/profiles/-", "/profiles/4", "/profiles/0/id", "/missing"):
            with self.subTest(pointer=pointer):
                self.scoped_catalog()
                self.manifest["sources"][0]["id_field"]["scopes"][0]["pointer"] = pointer
                with self.assertRaises(ProjectSpecError):
                    self.validate()

    def test_unscoped_duplicate_definitions_remain_invalid(self):
        self.scoped_catalog()
        self.manifest["sources"][0].update(id_field="id", ids=["runner"])
        self.manifest["coverage"] = [{**self.coverage[0], "source_id": "runner"}]
        with self.assertRaises(ProjectSpecError):
            self.validate()

    def test_malformed_or_unused_scope_declarations_are_rejected(self):
        for selector in ({}, {"name": "id", "scopes": []}, {"name": [], "scopes": [{}]},
                         {"name": "id", "scopes": [{"pointer": "/profiles", "namespace": {}}]},
                         {"name": "id", "scopes": [{"pointer": "/profiles", "namespace": "bad space"}]}):
            with self.subTest(selector=selector):
                self.scoped_catalog()
                self.manifest["sources"][0]["id_field"] = selector
                with self.assertRaises(ProjectSpecError):
                    self.validate()
        self.scoped_catalog({"profiles": [{"id": "runner"}], "workloads": [{"id": "runner"}],
                             "unused": []})
        self.manifest["sources"][0]["id_field"]["scopes"].append(
            {"pointer": "/unused", "namespace": "Empty"})
        with self.assertRaises(ProjectSpecError):
            self.validate()

    def test_qualified_ids_still_reject_cross_source_definitions(self):
        self.scoped_catalog()
        original = self.project / "docs/contracts/acceptance.json"
        (self.project / "docs/contracts/duplicate.json").write_bytes(original.read_bytes())
        self.manifest["sources"].append({**copy.deepcopy(self.manifest["sources"][0]),
                                        "path": "docs/contracts/duplicate.json"})
        with self.assertRaisesRegex(ProjectSpecError, "multiple normative definitions"):
            self.validate()

    def test_source_drift_conflicts_and_missing_references_fail(self):
        for mutate in (
            lambda: self.manifest["conflicts"].append("contradiction"),
            lambda: self.manifest["sources"][0]["references"].append("missing.json"),
            lambda: self.manifest["sources"][0].update(sha256="f" * 64),
        ):
            original = copy.deepcopy(self.manifest)
            mutate()
            with self.assertRaises(ProjectSpecError):
                self.validate()
            self.manifest = original

    def test_malformed_and_unmapped_dispositions_fail(self):
        for field, value in (
            ("features", [{}]),
            ("requirements", ["REQ-999"]),
            ("source_id", {}),
        ):
            original = copy.deepcopy(self.manifest)
            self.manifest["coverage"][0][field] = value
            with self.assertRaises(ProjectSpecError):
                self.validate()
            self.manifest = original

    def program(self):
        return {
            "schema": "workflow/program-v2", "uat_criteria": [],
            "phases": [
                {"id": "Phase0", "depends_on": [], "exit_criteria": [self.ids[0]]},
                {"id": "W01", "depends_on": ["Phase0"], "exit_criteria": self.ids[1:]},
            ],
            "slices": [
                {
                    "id": "SLICE-001",
                    "phase": "W01",
                    "depends_on": [],
                    "feature_ids": ["FEAT-001"],
                    "requirement_ids": ["REQ-001"],
                    "criteria": self.ids[1:],
                    "regression_criteria": [self.ids[0]],
                    "change_kind": "runtime",
                    "implementation_coverage": {c: ["core-check"] for c in self.ids},
                }
            ],
        }

    def planning(self, value=None, *, mode="supplied"):
        return {
            "mode": mode, "sources": ["docs/contracts/acceptance.json"],
            "rationale": "Reviewed source milestones" if mode == "supplied" else
                         "Derived outcome milestones from prerequisite and acceptance analysis",
            "phases": copy.deepcopy((value or self.program())["phases"]),
        }

    def test_external_phase_and_full_obligation_plan(self):
        value = self.program()
        self.assertEqual(validate_definition(value, self.coverage, self.planning(value)), value)

    def phased_scenario(self, mode):
        """Reviewed planning fixtures exercise admission, not model inference."""
        phases, slices = [], []
        for index in range(4):
            phase_id = f"Milestone{index + 1}"
            criteria = self.ids[index * 150:(index + 1) * 150] if index < 3 else self.ids[450:]
            phases.append({"id": phase_id, "depends_on": [phases[-1]["id"]] if phases else [],
                           "exit_criteria": criteria})
            for part in (criteria[:75], criteria[75:]):
                slices.append({"id": f"SLICE-{len(slices) + 1:03d}", "phase": phase_id,
                               "depends_on": [slices[-1]["id"]] if slices else [],
                               "feature_ids": ["FEAT-001"], "requirement_ids": ["REQ-001"],
                               "criteria": part, "regression_criteria": [], "change_kind": "runtime",
                               "implementation_coverage": {c: ["core-check"] for c in part}})
        value = {"schema": "workflow/program-v2", "uat_criteria": [], "phases": phases, "slices": slices}
        if mode == "supplied":
            body = "# Reviewed roadmap\n" + "\n".join(
                f"{p['id']} after {', '.join(p['depends_on']) or 'none'}: {', '.join(p['exit_criteria'])}"
                for p in phases)
            (self.project / "docs/contracts/roadmap.md").write_text(body)
            self.manifest["sources"].append({
                "path": "docs/contracts/roadmap.md", "sha256": hashlib.sha256(body.encode()).hexdigest(),
                "authority": "normative", "role": "design", "ids": [], "references": [], "id_field": None})
        self.manifest["planning"] = self.planning(value, mode=mode)
        if mode == "supplied":
            self.manifest["planning"]["sources"] = ["docs/contracts/roadmap.md"]
        return value

    def test_supplied_phases_split_into_multiple_bounded_slices(self):
        value = self.phased_scenario("supplied")
        bundle = self.validate()
        self.assertEqual(validate_definition(value, bundle["coverage"], bundle["planning"]), value)
        self.assertEqual(len(value["slices"]), 8)
        self.assertEqual({c for row in value["slices"] for c in row["criteria"]}, set(self.ids))

    def test_unphased_source_accepts_reviewed_derived_milestones(self):
        value = self.phased_scenario("derived")
        bundle = self.validate()
        # The sole source is a flat acceptance catalog, with no supplied phases.
        self.assertEqual(bundle["source_count"], 1)
        self.assertEqual(bundle["planning"]["mode"], "derived")
        self.assertEqual(validate_definition(value, bundle["coverage"], bundle["planning"]), value)

    def test_supplied_phase_identity_dependency_and_exit_drift_rejected(self):
        value = self.phased_scenario("supplied")
        planning = self.validate()["planning"]
        for field, changed in (("id", "InventedPhase"), ("depends_on", []), ("exit_criteria", [self.ids[150]])):
            with self.subTest(field=field):
                candidate = copy.deepcopy(value)
                candidate["phases"][1][field] = changed
                if field == "id":
                    for row in candidate["slices"]:
                        if row["phase"] == "Milestone2":
                            row["phase"] = changed
                    candidate["phases"][2]["depends_on"] = [changed]
                with self.assertRaisesRegex(WorkflowError, "reviewed source phase plan"):
                    validate_definition(candidate, self.coverage, planning)

    def test_missing_planning_allows_inventory_but_not_program_admission(self):
        bundle = self.validate()
        self.assertIsNone(bundle["planning"])
        with self.assertRaisesRegex(WorkflowError, "reviewed supplied or derived"):
            validate_definition(self.program(), bundle["coverage"], bundle["planning"])

    def test_phase_planning_rejects_missing_provenance_and_unknown_sources(self):
        for field, value in (("mode", "automatic"), ("sources", []),
                             ("sources", ["docs/contracts/unread.md"]), ("rationale", " "),
                             ("phases", [])):
            with self.subTest(field=field, value=value):
                self.manifest["planning"] = self.planning()
                self.manifest["planning"][field] = value
                with self.assertRaises(ProjectSpecError):
                    self.validate()

    def test_contradictory_reviewed_phase_order_is_not_silently_repaired(self):
        value = self.phased_scenario("derived")
        value["phases"][0]["depends_on"] = [value["phases"][-1]["id"]]
        self.manifest["planning"]["phases"] = copy.deepcopy(value["phases"])
        bundle = self.validate()
        with self.assertRaisesRegex(WorkflowError, "dependency cycle"):
            validate_definition(value, bundle["coverage"], bundle["planning"])

    def test_derived_plan_cannot_drop_future_obligations(self):
        value = self.phased_scenario("derived")
        value["phases"].pop()
        value["slices"] = value["slices"][:-2]
        self.manifest["planning"]["phases"] = copy.deepcopy(value["phases"])
        bundle = self.validate()
        with self.assertRaisesRegex(WorkflowError, "missing from program coverage"):
            validate_definition(value, bundle["coverage"], bundle["planning"])

    def test_changed_planning_requires_new_accepted_manifest_digest(self):
        self.phased_scenario("derived")
        bundle = self.validate()
        self.manifest["planning"]["rationale"] = "Changed milestone decision"
        (self.project / "docs/contracts/manifest.json").write_text(json.dumps(self.manifest))
        with self.assertRaisesRegex(ProjectSpecError, "new objective revision"):
            validate_bundle(self.project, "docs/contracts/manifest.json", bundle["sha256"])

    def test_phase_plan_is_enforced_on_admission_and_revalidation(self):
        from workflow_program import admit, _verify_inputs
        from workflow_state import digest, write

        for missing in (False, True):
            with self.subTest(missing=missing):
                value = self.program()
                self.manifest["planning"] = None if missing else self.planning(value)
                bundle = self.validate()
                value["phases"][1]["depends_on"] = []
                inputs = {"manifest": "docs/contracts/manifest.json", "manifest_sha256": bundle["sha256"],
                          "program_sha256": digest(value)}
                run_dir = self.project / ("missing" if missing else "drifted")
                run = {"owner": "agentic-sdlc", "status": "running", "fence": None,
                       "project_root": str(self.project)}
                with (mock.patch("workflow_program.accepted", return_value=(run, {}, {"inputs": inputs, "completion": {"boundary": "reviewed-pr"}})),
                      mock.patch("workflow_impact.spec_checkout", return_value=self.project)):
                    with self.assertRaisesRegex(WorkflowError, "reviewed"):
                        admit(run_dir, value)
                self.assertFalse((run_dir / "program").exists())
                # A correctly hashed file is still insufficient at subsequent verification.
                write(run_dir / "program" / (digest(value) + ".json"), value)
                with self.assertRaisesRegex(WorkflowError, "reviewed"):
                    _verify_inputs(run_dir, self.project, inputs)

    def test_obsolete_source_manifest_is_rejected_without_conversion(self):
        self.manifest["schema"] = "maintain-project-specs/source-bundle-v1"
        with self.assertRaises(ProjectSpecError):
            self.validate()

    def test_future_slice_and_phase_dependencies_rejected(self):
        value = self.program()
        second = {**value["slices"][0], "id": "SLICE-002"}
        value["slices"].append(second)
        value["slices"][0]["depends_on"] = ["SLICE-002"]
        with self.assertRaises(WorkflowError):
            validate_definition(value, self.coverage, self.planning(value))
        value["slices"][0]["depends_on"] = []
        second["phase"] = "Phase0"
        with self.assertRaises(WorkflowError):
            validate_definition(value, self.coverage, self.planning(value))

    def test_all_source_obligations_remain_scheduled(self):
        value = self.program()
        value["slices"][0]["criteria"] = self.ids[1:-1]
        value["phases"][1]["exit_criteria"] = self.ids[1:-1]
        with self.assertRaises(WorkflowError):
            validate_definition(value, self.coverage, self.planning(value))

    def test_phase_only_exit_without_a_runner_route_is_rejected(self):
        value = self.program()
        value["slices"][0]["criteria"] = self.ids[1:-1]
        value["slices"][0]["implementation_coverage"].pop(self.ids[-1])
        with self.assertRaisesRegex(WorkflowError, "phase exit criteria"):
            validate_definition(value, self.coverage, self.planning(value))

    def test_fresh_input_admission_stages_exact_snapshot_and_pair(self):
        self.validate()
        manifest = (self.project / "docs/contracts/manifest.json").read_bytes()

        def git(*args):
            return subprocess.check_output(
                ["git", "-C", str(self.project), *args],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()

        git("init", "-b", "candidate")
        git("config", "user.email", "test@example.com")
        git("config", "user.name", "Fixture")
        git("commit", "--allow-empty", "-m", "initial")
        head = git("rev-parse", "HEAD")
        snapshot = {
            "inputs": {
                "manifest": "docs/contracts/manifest.json",
                "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
            }
        }
        run = {
            "owner": "agentic-sdlc",
            "project_root": str(self.project),
            "git_root": str(self.project),
        }
        from workflow_program import admit_inputs

        # The run home lives outside the git project, as on a real SDLC run, so
        # the admission lock in run_dir.parent is never scanned as an untracked
        # repository change.
        run_home = tempfile.TemporaryDirectory()
        self.addCleanup(run_home.cleanup)
        run_dir = Path(run_home.name).resolve() / "private"

        with (
            mock.patch("workflow_program.accepted", return_value=(run, {}, snapshot)),
            mock.patch("workflow_objectives.check_dispatch"),
        ):
            (self.project / "unrelated.txt").write_text("preserve\n")
            with self.assertRaisesRegex(WorkflowError, "unrelated"):
                admit_inputs(run_dir)
            self.assertEqual(git("diff", "--cached", "--name-only"), "")
            (self.project / "unrelated.txt").unlink()
            result = admit_inputs(run_dir)
        self.assertEqual(git("rev-parse", "HEAD"), head)
        self.assertEqual(
            set(git("diff", "--cached", "--name-only").splitlines()),
            set(result["paths"]),
        )


def task(i, dependencies=(), path=None):
    return TaskPlan(
        f"TASK-{i:04d}",
        i,
        ("REQ-001",),
        "implement",
        tuple(dependencies),
        (WriteClaim("exact", path or f"src/{i}.py"),),
        (),
        "tests",
        "passes",
        "stop",
        None,
        None,
        True,
        ("FEAT-001",),
    )


class ScaleTests(unittest.TestCase):
    def test_more_than_two_thousand_tasks_in_both_chain_orders(self):
        for forward in (False, True):
            tasks = [
                task(
                    i,
                    [f"TASK-{i + 1:04d}"]
                    if forward and i < 2100
                    else [f"TASK-{i - 1:04d}"]
                    if not forward and i > 1
                    else [],
                )
                for i in range(1, 2101)
            ]
            waves = build_dependency_waves(tasks)
            self.assertEqual(len(waves), 2100)
            self.assertTrue(all(len(w) == 1 for w in waves))

    def test_fanout_fanin_bounded_batches_and_cross_feature_mapping(self):
        tasks = [task(1)] + [
            replace(task(i, ["TASK-0001"]), feature_ids=(f"FEAT-{i % 2 + 1:03d}",))
            for i in range(2, 2101)
        ]
        tasks.append(task(2101, [t.task_id for t in tasks[1:]]))
        waves = build_dependency_waves(tasks)
        self.assertLessEqual(max(map(len, waves)), 8)
        self.assertEqual(waves[-1][0].task_id, "TASK-2101")
        positions = {t.task_id: i for i, wave in enumerate(waves) for t in wave}
        self.assertTrue(
            all(
                positions[d] < positions[t.task_id]
                for t in tasks
                for d in t.dependencies
            )
        )

    def test_cycles_and_conflicting_claims(self):
        with self.assertRaises(ExecutionError):
            build_dependency_waves([task(1, ["TASK-0002"]), task(2, ["TASK-0001"])])
        waves = build_dependency_waves(
            [task(i, path="shared.py") for i in range(1, 2101)]
        )
        self.assertEqual(len(waves), 2100)


class DeliveredProgramTests(unittest.TestCase):
    def test_completed_slice_cannot_acquire_new_obligations_or_move(self):
        import workflow_program as program
        from workflow_state import digest, write

        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary).resolve()
            original = {"slices": [{"id": "SLICE-001", "criteria": ["AC1"]}]}
            prior_digest = digest(original)
            write(run / "program" / (prior_digest + ".json"), original)
            completed = {"schema": "workflow/delivery-completion-v1", "execution_id": "SLICE-001", "review": {"admission": {}}}
            write(run / "delivery/SLICE-001/completion.json", completed)
            with (
                mock.patch(
                    "workflow_delivery.verify_completion_with_admission",
                    return_value=(completed, {"inputs": {"program_sha256": prior_digest}}),
                ),
            ):
                program._preserve_delivered_slices(run, original)
                for candidate in (
                    {"slices": [{"id": "SLICE-001", "criteria": ["AC1", "AC2"]}]},
                    {"slices": []},
                    {"slices": [{"id": "SLICE-002"}, original["slices"][0]]},
                ):
                    with (
                        self.subTest(candidate=candidate),
                        self.assertRaises(WorkflowError),
                    ):
                        program._preserve_delivered_slices(run, candidate)
                program._preserve_delivered_slices(
                    run,
                    {
                        "slices": original["slices"]
                        + [{"id": "SLICE-002", "criteria": ["AC2"]}]
                    },
                )

    def test_full_completion_requires_current_evidence_beyond_phase_exit_subset(self):
        import workflow_program as program
        from workflow_state import write

        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary).resolve()
            write(
                run / "delivery/SLICE-001/completion.json",
                {"schema": "workflow/delivery-completion-v1", "review": {"admission": {}}},
            )
            definition = {
                "uat_criteria": [],
                "phases": [],
                "slices": [
                    {
                        "id": "SLICE-001",
                        "criteria": ["AC1", "AC2"],
                        "regression_criteria": [],
                    }
                ],
            }
            inputs = {
                "definition": definition,
                "bundle": {"obligation_basis": {"AC1": "current", "AC2": "current"}},
            }
            with (
                mock.patch.object(
                    program,
                    "accepted",
                    return_value=({"project_root": str(run)}, {}, {"inputs": {}}),
                ),
                mock.patch.object(program, "verify_inputs", return_value=inputs),
                mock.patch("workflow_impact.spec_checkout", return_value=run),
                mock.patch.object(program, "_delivery"),
                mock.patch("workflow_delivery_admission.verify_receipt") as receipt,
            ):
                receipt.return_value = {
                    "criteria": {"AC1": {}},
                    "obligation_basis": {"AC1": "current"},
                }
                with self.assertRaises(WorkflowError):
                    program.require_complete(run)
                receipt.return_value = {
                    "criteria": {"AC1": {}, "AC2": {}},
                    "obligation_basis": {"AC1": "current", "AC2": "old"},
                }
                with self.assertRaises(WorkflowError):
                    program.require_complete(run)
                receipt.return_value["obligation_basis"]["AC2"] = "current"
                program.require_complete(run)


class CompletionPreservationTests(unittest.TestCase):
    """Exercise real completion/admission hashes with isolated upstream gates."""

    def setUp(self):
        import workflow_delivery as delivery
        import workflow_delivery_admission as admission
        import workflow_execution as execution
        from workflow_state import digest, read, write
        from workflow_validation import digest as check_digest

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve()
        self.program = {"slices": [{"id": f"SLICE-{number:03d}", "criteria": ["AC1"]}
                                  for number in (1, 2)]}
        program_sha = digest(self.program)
        write(self.run / "program" / (program_sha + ".json"), self.program)
        self.references = []
        check = {"id": "core", "argv": ["check-core"]}
        self.verifier = mock.Mock(wraps=admission.verify_receipt)
        for patch in (
            mock.patch.object(delivery, "verify_receipt", self.verifier),
            mock.patch.object(admission, "verify_receipt", self.verifier),
            mock.patch.object(admission, "_checks", return_value=[check]),
            mock.patch.object(execution, "_load_coordinator", side_effect=lambda run, selected:
                              read(run / "execution" / selected / "coordinator.json")),
            mock.patch("workflow_validation.verify_recorded_wave"),
            mock.patch("workflow_task_acceptance.verify_final_snapshot"),
            mock.patch("workflow_task_acceptance.repository", return_value=self.run),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        for position, row in enumerate(self.program["slices"]):
            selected = row["id"]
            write(self.run / "program/claims" / (selected + ".json"), {
                "schema": "workflow/program-claim-v1", "execution_id": selected,
                "program_sha256": program_sha, "position": position, "slice": row,
            })
            write(self.run / "execution" / selected / "coordinator.json", {
                "status": "done", "promoted_head": "a" * 40,
                "final_evidence": "executed", "wave_ids": ["WAVE-001"],
            })
            write(execution.wave_path(self.run, selected, "WAVE-001"), {"status": "done"})
            receipt = {
                "schema": admission.SCHEMA, "execution_id": selected, "head": "a" * 40,
                "basis_sha256": "b" * 64, "inputs": {"program_sha256": program_sha},
                "implementation": admission._proof(self.run, selected), "criteria": ["AC1"],
                "validation": {"checks": [check], "coverage": {"AC1": ["core"]},
                               "outcomes": [{"id": "core", "outcome": "passed", "exit_code": 0,
                                             "local_group_quiescent": True, "output_complete": True,
                                             "check_sha256": check_digest(check)}]},
                "uat_policy": {}, "uat": {"status": "not_requested", "delivery_eligible": True,
                                          "policy_sha256": digest({})}, "task_acceptance": None,
            }
            fingerprint = digest(receipt)
            path = self.run / "delivery-admission" / selected / (fingerprint + ".json")
            write(path, receipt)
            write(path.with_suffix(".produced.json"), {"sha256": fingerprint})
            reference = {"receipt": str(path.relative_to(self.run)), "sha256": fingerprint}
            self.references.append(reference)
            review = {"admission": reference}
            intent = {"repository": "owner/repo", "pr": position + 1, "head": "a" * 40,
                      "base": "main", "base_sha": "c" * 40, "review_id": position + 1,
                      "method": "squash", "base_repository_id": 1, "head_repository_id": 1,
                      "head_repository": "owner/repo", "head_ref": "candidate"}
            submission = {**intent, "status": "merged", "result_sha": "d" * 40,
                          "review_sha256": digest(review)}
            root = self.run / "delivery" / selected
            write(root / "submission.json", submission)
            write(root / "completion.json", {
                "schema": "workflow/delivery-completion-v1", "status": "result-verified",
                "execution_id": selected, "submission_sha256": digest(submission),
                "intent": intent, "review": review, "result_sha": "d" * 40,
                "ci": {"result_sha": "d" * 40, "outcome": "ci-verified"},
                "pages": {"outcome": "not-applicable"},
            })

    def preserve(self):
        from workflow_program import _preserve_delivered_slices
        _preserve_delivered_slices(self.run, self.program)

    def test_one_admission_verification_per_completed_slice_per_observation(self):
        for _ in range(2):
            self.verifier.reset_mock()
            self.preserve()
            self.assertEqual(self.verifier.call_count, len(self.references))
            self.verifier.assert_has_calls([
                mock.call(self.run, reference, current=False) for reference in self.references
            ], any_order=True)

    def test_later_observations_reject_changed_completion_admission_and_wave(self):
        from workflow_state import read, write

        cases = (
            (self.run / "delivery/SLICE-001/completion.json", {"result_sha": "f" * 40},
             "merged-result evidence changed"),
            (self.run / self.references[0]["receipt"], {"criteria": []},
             "delivery admission was not produced or changed"),
            (self.run / "execution/SLICE-001/waves/WAVE-001.json", {"changed": True},
             "implementation evidence changed"),
        )
        for path, changes, message in cases:
            with self.subTest(evidence=path.name, changes=changes):
                self.preserve()
                original = read(path)
                write(path, {**original, **changes})
                with self.assertRaisesRegex(WorkflowError, message):
                    self.preserve()
                write(path, original)
                self.preserve()


if __name__ == "__main__":
    unittest.main()
