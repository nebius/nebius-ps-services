"""Progress is an observational presentation, never scheduler or native authority."""
import unittest
import re
import copy
from unittest import mock

import workflow_progress as progress
import workflow_statistics as statistics
from workflow_state import digest, read, write

NOW = "2026-11-27T12:00:00+00:00"


def sample(count=2):
    ids = [f"TASK-{i:03d}" for i in range(1, count + 1)]
    tasks = [{"execution": "SLICE-002", "task_id": tid, "id": "SLICE-002/" + tid,
              "wave": "WAVE-001", "status": "running", "attempt": 1,
              "worker_session_hash": digest(tid), "worker_started_at": NOW,
              "last_heartbeat_at": NOW, "heartbeat_phase": "implementing",
              "accepted": False, "integrated": False, "dependencies": []} for tid in ids]
    return {"tasks": tasks, "planned_waves": {}, "executions": [{"id": "SLICE-002",
             "status": "waves_running", "active_slots": count,
             "waves": [{"wave_id": "WAVE-001", "status": "running", "task_ids": ids}]}],
            "progress_inputs": {"slices": [{"id": "SLICE-001", "depends_on": []},
                                {"id": "SLICE-002", "depends_on": ["SLICE-001"]}],
             "delivered": [{"id": "SLICE-001", "boundary": "local-promoted", "record_sha256": "a" * 64}],
             "total": 2, "phases": {"SLICE-002": {"phase": "sdlc-implement-plan", "status": "running"}},
             "gaps": [], "delivery_evidence": "owner-record-bindings; historical qualification not replayed"}}


class ProgressTests(unittest.TestCase):
    def test_purpose_comes_from_task_names_and_changes_presentation(self):
        state = sample(1)
        state["tasks"][0]["name"] = "Implement authenticated permission review and durable approval ingress"
        before = copy.deepcopy(state)
        result = progress.view(state, NOW)
        self.assertEqual(state, before)
        self.assertIn("scope: authenticated", result["tree"])
        self.assertIn("permission review", result["tree"])
        self.assertIn("WAVE-001 | running | 1 task", result["tree"])
        self.assertIn("Implement authenticated permission", result["tree"])
        self.assertEqual(result["frontier"][0]["scope_source"], "member task names")
        purpose = result["frontier"][0]["tasks"][0]["purpose"]
        self.assertLessEqual(len(purpose), progress.PURPOSE_WIDTH)
        self.assertTrue(purpose.endswith("..."))
        state["tasks"][0]["name"] = "Document command admission"
        self.assertNotEqual(progress.view(state, NOW)["id"], result["id"])
        state["tasks"][0]["name"] = "Review: agent's permission changes."
        self.assertNotEqual(progress.view(state, NOW)["frontier"][0]["scope"], "purpose unavailable")
        self.assertEqual(progress._excerpt(progress._purpose_words(
            "Document permission reviews and command admission")),
            "Docs permission reviews command admission")
        self.assertNotIn("append- ...", progress._excerpt(progress._purpose_words(
            "Project access administration append-only migration oracle")))

    def test_purpose_rejects_entire_unsafe_input_before_shortening(self):
        for name in ('Public API /private/customer/token', 'Public API https://example.invalid',
                     'Safe title ' * 20 + '[private reference]', 'a" --> evil["',
                     'Public API\x1b[31m', 'Public API\nrun command', 'unavailable',
                     'Safe title ' + 'a' * 64, None):
            with self.subTest(name=name):
                state = sample(1)
                state["tasks"][0]["name"] = name
                result = progress.view(state, NOW)
                self.assertEqual(result["frontier"][0]["tasks"][0]["purpose"], "purpose unavailable")
                self.assertEqual(result["frontier"][0]["scope"], "purpose unavailable")
                self.assertNotIn("example.invalid", result["text"] + result["diagram"])
                self.assertNotIn("private reference", result["text"] + result["diagram"])

    def test_hidden_detail_partition_reconciles_retired_deferred_and_limits(self):
        state = sample(6)
        for task in state["tasks"]:
            task["name"] = "Implement permission checks"
        retired = {**state["tasks"][0], "task_id": "TASK-099", "wave": "WAVE-099",
                   "status": "superseded", "dependencies": []}
        state["retired_tasks"] = [retired]
        state["executions"][0]["waves"].insert(0, {
            "wave_id": "WAVE-099", "status": "superseded", "task_ids": ["TASK-099"]})
        deferred_task = {**retired, "execution": "SLICE-003", "task_id": "TASK-001",
                         "wave": "WAVE-001", "status": "blocked"}
        state["tasks"].append(deferred_task)
        state["tasks"].append({**deferred_task, "task_id": "TASK-002", "wave": "WAVE-002",
                               "status": "planned", "dependencies": ["TASK-001"]})
        state["tasks"][0]["dependencies"] = ["TASK-099"]
        state["executions"].append({"id": "SLICE-003", "status": "deferred", "waves": [
            {"wave_id": "WAVE-001", "status": "running", "task_ids": ["TASK-001"]},
            {"wave_id": "WAVE-002", "status": "planned", "task_ids": ["TASK-002"]}]})
        state["progress_inputs"]["slices"].append({"id": "SLICE-003", "depends_on": []})
        state["progress_inputs"]["total"] = 3
        result = progress.view(state, NOW)
        counts = result["detail_counts"]
        for kind, total in counts["total"].items():
            self.assertEqual(counts["shown"][kind] + counts["hidden"][kind], total)
        reasons = counts["hidden_work_by_reason"]
        self.assertEqual(reasons["history"]["tasks"], 1)
        self.assertEqual(reasons["deferred"]["tasks"], 2)
        self.assertEqual(reasons["limit"]["tasks"], 2)
        self.assertEqual(counts["total"]["tasks"], 9)
        self.assertEqual(counts["shown"], {"slices": 2, "waves": 1, "tasks": 4,
                                          "workers": 4, "dependencies": 0})
        self.assertEqual(counts["hidden"]["dependencies"], 5)
        self.assertEqual(len(re.findall(r'^  n\d+\["TASK-', result["diagram"], re.M)), 4)
        self.assertEqual(result["counts"]["delivered"], 1)
        self.assertEqual(result["counts"]["workflow_claims"], 6)
        self.assertIn("history: 1 wave, 1 task", result["tree"])
        self.assertRegex(result["tree"], r"deferred: 2\s+waves, 2 tasks")
        self.assertNotIn("Outside view", result["text"])
        # Deferral changes visibility, not which retained records are counted.
        state["executions"][0]["status"] = "deferred"
        later = progress.view(state, NOW)["detail_counts"]
        self.assertEqual(later["total"]["tasks"], 9)
        self.assertEqual(later["hidden_work_by_reason"]["history"]["tasks"], 1)
        self.assertEqual(later["hidden_work_by_reason"]["deferred"]["tasks"], 8)

    def test_closed_wave_cannot_project_a_stale_running_task_as_a_worker(self):
        state = sample(1)
        state["executions"][0]["waves"][0]["status"] = "done"
        result = progress.view(state, NOW)
        self.assertEqual(result["counts"]["workflow_claims"], 0)
        self.assertEqual(result["detail_counts"]["total"]["workers"], 0)
        self.assertEqual(result["detail_counts"]["hidden_work_by_reason"]["history"]["tasks"], 1)
        self.assertNotIn("Worker 1", result["tree"])

    def test_execution_milestones_do_not_invent_workers_or_delivery(self):
        expected = {"specs_prepared": "specifications prepared", "tdd_sealed": "TDD sealed",
                    "repair_required": "repair required", "sealed": "sealed", "promoted": "promoted",
                    "cleanup": "cleanup", "design_revision_pending": "design revision pending",
                    "test_revision_pending": "test revision pending",
                    "validation_revision_pending": "validation revision pending",
                    "source_revision_pending": "source revision pending"}
        for status, label in expected.items():
            with self.subTest(status=status):
                state = sample(0)
                state["executions"][0]["status"] = status
                result = progress.view(state, NOW)
                self.assertEqual(result["frontier"][0]["state"], status)
                self.assertIn("SLICE-002 | " + label, result["tree"])
                self.assertIn(label, result["diagram"].replace("<br>", " "))
                self.assertEqual(result["counts"]["delivered"], 1)
                self.assertEqual(result["counts"]["workflow_claims"], 0)
                self.assertEqual(result["counts"]["reserved"], 0)
                self.assertIsNone(result["counts"]["native_running"])
        state["executions"][0]["status"] = 'private_status"] --> injected["'
        unknown = progress.view(state, NOW)
        self.assertEqual(unknown["frontier"][0]["state"], "unknown")
        self.assertNotIn("private_status", unknown["text"] + unknown["diagram"])

    def test_documented_output_checkpoints_and_diagnosis_have_safe_labels(self):
        expected = {"plan_locked": "Plan locked", "execution_prepared": "Execution prepared",
                    "tests_red": "Tests: expected red", "tests_ready": "Tests ready",
                    "troubleshoot": "Diagnosis"}
        for phase, label in expected.items():
            with self.subTest(phase=phase):
                state = sample(1)
                state["tasks"][0].update(status="planned", attempt=0, worker_started_at=None)
                state["progress_inputs"] = progress.collect({
                    "phase/SLICE-002/current-state.json": {
                        "current_phase": phase, "status": "running"}},
                    {"slices": [{"id": "SLICE-002", "depends_on": []}]})
                result = progress.view(state, NOW)
                self.assertEqual(result["frontier"][0]["phase"], phase)
                self.assertIn(label, result["diagram"])
                self.assertEqual(result["counts"]["workflow_claims"], 0)

    def test_two_claims_are_not_native_concurrency_or_planned_parallelism(self):
        state = sample()
        result = progress.view(state, NOW)
        self.assertEqual(result["counts"]["workflow_claims"], 2)
        self.assertIsNone(result["counts"]["native_running"])
        self.assertIn("2 concurrent workflow claims", result["summary"])
        self.assertEqual(result["tree"].count("| attempt 1"), 2)
        self.assertNotIn(state["tasks"][0]["worker_session_hash"], result["diagram"])
        for row in state["tasks"]:
            row.update(status="assigned", worker_started_at=None)
        pending = progress.view(state, NOW)
        self.assertEqual(pending["counts"]["workflow_claims"], 0)
        self.assertEqual(pending["counts"]["reserved"], 2)
        self.assertNotIn("| attempt", pending["diagram"])

    def test_serial_waves_and_task_dependencies_are_separate_edges(self):
        state = sample()
        state["tasks"][1].update(wave="WAVE-002", status="planned", dependencies=["TASK-001"])
        state["executions"][0]["waves"] = [
            {"wave_id": "WAVE-001", "status": "running", "task_ids": ["TASK-001"]},
            {"wave_id": "WAVE-002", "status": "planned", "task_ids": ["TASK-002"]}]
        result = progress.view(state, NOW)
        self.assertEqual(result["counts"]["workflow_claims"], 1)
        self.assertIn("-. next wave .->", result["diagram"])
        self.assertIn("-. requires .->", result["diagram"])

    def test_deferred_terminal_and_result_bound_allocations_are_not_workers(self):
        state = sample()
        for terminal in ("blocked", "terminated", "submitted", "replan_required", "finished"):
            with self.subTest(terminal=terminal):
                for row in state["tasks"]:
                    row["status"] = terminal
                self.assertEqual(progress.view(state, NOW)["counts"]["workflow_claims"], 0)
        state = sample()
        state["executions"][0]["status"] = "deferred"
        result = progress.view(state, NOW)
        self.assertEqual((result["counts"]["workflow_claims"], result["counts"]["reserved"]), (0, 0))
        self.assertEqual(result["counts"]["deferred"], 1)
        self.assertNotIn("| attempt", result["diagram"])

    def test_heartbeat_churn_is_deduplicated_but_phase_and_attempt_changes_are_not(self):
        state = sample(1)
        first = progress.view(state, NOW)
        state["tasks"][0]["last_heartbeat_at"] = "2026-11-27T11:59:00+00:00"
        old = progress.view(state, NOW)
        self.assertEqual(first["id"], old["id"])
        self.assertEqual(old["frontier"][0]["tasks"][0]["heartbeat_age_seconds"], 60)
        state["tasks"][0]["attempt"] = 2
        self.assertNotEqual(progress.view(state, NOW)["id"], first["id"])
        state["tasks"][0]["attempt"] = 1
        state["tasks"][0]["heartbeat_phase"] = "validating"
        self.assertNotEqual(progress.view(state, NOW)["id"], first["id"])

    def test_no_program_no_tasks_and_historical_observation(self):
        self.assertIsNone(progress.view({}, NOW))
        state = {"tasks": [], "executions": [], "progress_inputs": progress.collect({}, {})}
        unknown = progress.view(state, NOW)
        self.assertIsNone(unknown["counts"]["total"])
        self.assertIn("unavailable", unknown["summary"])
        self.assertNotIn("| attempt", unknown["diagram"])
        self.assertIn("HQ |", unknown["tree"])
        self.assertIn("Coordinator |", unknown["tree"])

    def test_injection_does_not_enter_labels(self):
        state = sample(1)
        state["tasks"][0]["name"] = '"] --> injected["private /home/example'
        state["tasks"][0]["heartbeat_phase"] = 'click injected "https://example.invalid"'
        rendered = progress.view(state, NOW)["diagram"]
        self.assertNotIn("injected", rendered)
        self.assertNotIn("/home", rendered)
        private = progress.collect({"phase/SLICE-002/current-state.json": {
            "current_phase": "customer_acme_internal", "status": "running"}}, {})
        self.assertEqual(private["phases"]["SLICE-002"]["phase"], "unknown")
        state["tasks"][0]["task_id"] = 'TASK-001"]'
        with self.assertRaises(ValueError):
            progress.view(state, NOW)

    def test_bounds_and_omissions_are_visible_and_full_facts_retained(self):
        result = progress.view(sample(100), NOW)
        nodes = [line for line in result["diagram"].splitlines() if '["' in line]
        self.assertLessEqual(len(nodes), progress.MAX_NODES)
        self.assertGreater(result["omitted"]["workers"], 0)
        self.assertEqual(len(result["frontier"][0]["tasks"]), 100)
        self.assertIn("Hidden detail (not totals)", result["diagram"])
        self.assertEqual(result["omitted"]["tasks"], 96)
        self.assertEqual(result["omitted"]["workers"], 96)
        self.assertEqual(result["tree"].count("| attempt 1"), 4)

    def test_wide_frontiers_preserve_claim_totals_with_explicit_terminal_omissions(self):
        small = progress.view(sample(2), NOW)
        wide = progress.view(sample(8), NOW)
        self.assertTrue(small["diagram"].startswith("flowchart TB"))
        self.assertTrue(wide["diagram"].startswith("flowchart TB"))
        self.assertEqual(wide["counts"]["workflow_claims"], 8)
        self.assertEqual(wide["tree"].count("| attempt 1"), 4)
        self.assertEqual(wide["omitted"]["tasks"], 4)
        self.assertIn("4 workers", wide["tree"])
        self.assertIn("1 dependency link", wide["diagram"])

    def test_terminal_subset_has_short_labels_and_equivalent_ascii_tree(self):
        state = sample(8)
        state["tasks"][1]["dependencies"] = ["TASK-001"]
        result = progress.view(state, NOW)
        graph, tree = result["diagram"], result["tree"]
        self.assertNotIn("classDef", graph)
        self.assertNotIn(":::", graph)
        self.assertTrue(tree.isascii())
        self.assertLessEqual(max(map(len, tree.splitlines())), 78)
        self.assertIn("|-- TASK-001 | running", tree)
        self.assertIn("`-- Worker 1 | attempt 1 | implementing reported", tree)
        self.assertIn("TASK-002 | running | purpose unavailable", tree)
        self.assertIn("requires TASK-001", tree)
        for label in re.findall(r'\["(.*?)"\]', graph):
            self.assertLessEqual(max(map(len, label.split("<br>"))), 40)
        self.assertLessEqual(len(graph.encode()), 16384)

    def test_dense_dependency_edges_are_bounded(self):
        state = sample(30)
        for index, task in enumerate(state["tasks"]):
            task.update(status="planned", dependencies=[t["task_id"] for t in state["tasks"][:index]])
        result = progress.view(state, NOW)
        self.assertLessEqual(sum("->" in line for line in result["diagram"].splitlines()), progress.MAX_EDGES)
        self.assertGreater(result["omitted"]["dependencies"], 0)

    def test_serial_dense_frontier_reserves_terminal_route_width(self):
        state = sample(12)
        waves = []
        for index, task in enumerate(state["tasks"], 1):
            task.update(wave=f"WAVE-{index:03d}", status="planned",
                        dependencies=[t["task_id"] for t in state["tasks"][:index-1]])
            waves.append({"wave_id": task["wave"], "status": "planned", "task_ids": [task["task_id"]]})
        state["executions"][0]["waves"] = waves
        result = progress.view(state, NOW)
        # At24 edges the official terminal renderer reports TooWide on this
        # frontier even with short labels; keep the qualified route budget.
        self.assertLessEqual(result["diagram"].count("->"), 18)
        self.assertGreater(result["omitted"]["dependencies"], 0)
        self.assertEqual(len(result["frontier"][0]["tasks"]), 12)
        self.assertLessEqual(max(map(len, result["tree"].splitlines())), 78)

    def test_local_delivery_requires_bound_producer_and_coordinator(self):
        program = {"slices": [{"id": "SLICE-001", "depends_on": []}]}
        coordinator = {"status": "done", "promoted_head": "b" * 40}
        completion = {"schema": "workflow/local-delivery-completion-v1", "status": "local-promoted",
                      "execution_id": "SLICE-001", "coordinator_sha256": digest(coordinator), "result_sha": "b" * 40}
        values = {"execution/SLICE-001/coordinator.json": coordinator,
                  "delivery/SLICE-001/completion.json": completion,
                  "delivery/SLICE-001/local-produced.json": {"schema": "workflow/local-delivery-producer-v1", "sha256": digest(completion)}}
        self.assertEqual(len(progress.collect(values, program)["delivered"]), 1)
        values["execution/SLICE-001/coordinator.json"] = {**coordinator, "status": "waves_completed"}
        invalid = progress.collect(values, program)
        self.assertEqual(invalid["delivered"], [])
        self.assertTrue(invalid["gaps"])
        values.pop("delivery/SLICE-001/completion.json")
        self.assertEqual(progress.collect(values, program)["delivered"], [])

    def test_remote_delivery_requires_bound_result_and_checks(self):
        program = {"slices": [{"id": "SLICE-001", "depends_on": []}]}
        submission = {"status": "merged", "result_sha": "b" * 40}
        completion = {"schema": "workflow/delivery-completion-v1", "status": "result-verified",
                      "execution_id": "SLICE-001", "submission_sha256": digest(submission), "result_sha": "b" * 40,
                      "ci": {"outcome": "ci-verified", "result_sha": "b" * 40}, "pages": {"outcome": "not-applicable"}}
        values = {"delivery/SLICE-001/submission.json": submission, "delivery/SLICE-001/completion.json": completion}
        self.assertEqual(progress.collect(values, program)["delivered"][0]["boundary"], "merge-verified")
        completion["ci"]["result_sha"] = "c" * 40
        self.assertEqual(progress.collect(values, program)["delivered"], [])
        completion["ci"]["result_sha"] = "b" * 40
        completion["ci"]["outcome"] = "pending"
        self.assertEqual(progress.collect(values, program)["delivered"], [])

    def test_dependency_and_run_pause_changes_are_material(self):
        state = sample()
        before = progress.view(state, NOW)
        state["progress_inputs"]["slices"][1]["depends_on"] = []
        changed = progress.view(state, NOW)
        self.assertNotEqual(before["id"], changed["id"])
        state["status"] = "paused"
        paused = progress.view(state, NOW)
        self.assertNotEqual(changed["id"], paused["id"])
        self.assertIn("paused", paused["diagram"])
        self.assertIn("pause", paused["next"])

    def test_terminal_run_retains_claim_history_without_dispatch_guidance(self):
        for status in ("cancelled", "failed", "interrupted", "done"):
            with self.subTest(status=status):
                state = sample()
                state["status"] = status
                result = progress.view(state, NOW)
                self.assertIn(f"Run {status}", result["summary"])
                self.assertIn(f"Coordinator | run {status}", result["tree"])
                self.assertIn("retained workflow claims", result["summary"])
                self.assertIn("retained claim", result["diagram"])
                self.assertNotIn("ordinary task admission", result["next"])
                self.assertNotIn("eligibility", result["next"])
                self.assertIsNone(result["counts"]["native_running"])


class NotificationTests(unittest.TestCase):
    def test_automatic_notifications_coalesce_view_and_preserve_historical_initial(self):
        from test_workflow_statistics import StorageTests, state, stamp
        fixture = StorageTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        old = state()
        with mock.patch.object(statistics, "snapshot", return_value=old), mock.patch.object(statistics, "clock", return_value=stamp(1, utc=NOW)):
            statistics.record(fixture.run, "accepted", initial=True)
        initial = (fixture.run / "statistics/initial.json").read_bytes()
        current = {**state(), **sample(1)}
        # Supply fields used by the existing full statistics projector.
        current["tasks"][0].update(definition_sha256="a" * 64, name="Test", component=None,
                                   touched_components=[], dispatched_at=NOW)
        with mock.patch.object(statistics, "snapshot", return_value=current), mock.patch.object(statistics, "clock", return_value=stamp(2, utc=NOW)):
            first = statistics.record(fixture.run, "start_task")
            self.assertTrue(first["presentation_changed"])
            self.assertIn("progress", first)
            current["tasks"][0]["last_heartbeat_at"] = "2026-11-27T11:59:59+00:00"
            second = statistics.record(fixture.run, "heartbeat")
            self.assertFalse(second["presentation_changed"])
            self.assertNotIn("progress", second)
            current["tasks"][0]["status"] = "submitted"
            third = statistics.record(fixture.run, "result")
            self.assertTrue(third["presentation_changed"])
            self.assertEqual(third["progress"]["counts"]["workflow_claims"], 0)
            current["progress_inputs"]["delivered"].append({"id": "SLICE-002", "boundary": "local-promoted", "record_sha256": "b" * 64})
            delivered = statistics.record(fixture.run, "complete_local")
            self.assertEqual(delivered["progress"]["new_deliveries"], ["SLICE-002"])
            self.assertIn("SLICE-002", delivered["progress"]["milestone"])
            self.assertNotIn("frontier", delivered["progress"])
            before = fixture.tree()
            self.assertIn("progress", statistics.status(fixture.run))
            self.assertEqual(fixture.tree(), before)
        self.assertEqual((fixture.run / "statistics/initial.json").read_bytes(), initial)
        rendered = (fixture.run / "statistics/current.md").read_text()
        self.assertIn("```text", rendered)
        self.assertIn("`-- Coordinator |", rendered)

    def test_real_claims_project_without_native_inference_or_owner_writes(self):
        from test_workflow_dispatch_status import DispatchStatusTests
        import workflow_execution as engine
        fixture = DispatchStatusTests()
        self.addCleanup(fixture.doCleanups)
        f = fixture.fixture(2)
        # Dispatch-only fixture omits the full statistics checkpoint and leaves
        # its synthetic locked plan public. Establish those fixture inputs once.
        f.plan.chmod(0o600)
        f.plan.with_suffix(".md.lock").chmod(0o600)
        write(f.run_dir / "checkpoints/checkpoint-0001.json", read(f.run_dir / "current-state.json"))
        write(f.run_dir / "checkpoints/latest.json", {"path": "checkpoints/checkpoint-0001.json"})
        assignments = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        for assignment in assignments:
            f.result_start(assignment)
        before = fixture.inventory(f.run_dir)
        report = statistics.status(f.run_dir)
        if report.get("status") == "unavailable":
            with statistics._read_lock(f.run_dir):
                statistics.snapshot(f.run_dir)
        self.assertIn("progress", report, report)
        self.assertEqual(report["progress"]["counts"]["workflow_claims"], 2)
        self.assertIsNone(report["progress"]["counts"]["native_running"])
        self.assertEqual(fixture.inventory(f.run_dir), before)

    def test_real_local_delivery_count_is_distinct_from_admitted_tasks(self):
        from test_workflow_factory_delivery import FactoryDeliveryTests
        from test_workflow_fixture import prepare_execution
        import workflow_execution as engine
        fixture = FactoryDeliveryTests()
        self.addCleanup(fixture.doCleanups)
        f = fixture.fixture()
        for path in (f.run_dir / "plans").glob("*.md*"):
            path.chmod(0o600)
        write(f.run_dir / "checkpoints/checkpoint-0001.json", read(f.run_dir / "current-state.json"))
        write(f.run_dir / "checkpoints/latest.json", {"path": "checkpoints/checkpoint-0001.json"})
        prepare_execution(f.run_dir, f.project, "SLICE-001", f.plans["SLICE-001"], None, session=f.session)
        engine.seal_tdd_base(f.run_dir, "SLICE-001", "test: progress criteria")
        fixture.implement(f, "SLICE-001", "a")
        self.assertEqual(statistics.status(f.run_dir)["progress"]["counts"]["delivered"], 0)
        fixture.promote(f, "SLICE-001")
        result = statistics.status(f.run_dir)
        if result.get("status") == "unavailable":
            with statistics._read_lock(f.run_dir):
                statistics.snapshot(f.run_dir)
        self.assertEqual((result["progress"]["counts"]["delivered"], result["progress"]["counts"]["total"]), (1, 3))


if __name__ == "__main__":
    unittest.main()
