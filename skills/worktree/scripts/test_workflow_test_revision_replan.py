"""Sequential stopped TEST repairs resume fresh graphs; native facts are fixtures."""

import copy
from pathlib import Path
import re
import unittest
from unittest import mock

import test_workflow_helper_cohort as cohort_fixtures
import test_workflow_test_helper_adoption as adoption_fixtures
from test_workflow_fixture import complete_wave, replan_future, seed_validation
from test_workflow_execution import capacity_fixture
import workflow_execution as engine
import workflow_impact as impact
import workflow_objectives as objectives
import workflow_task_acceptance as acceptance
import workflow_validation as validation
from workflow_state import WorkflowError, read, write


class SequentialTestRevisionReplanTests(unittest.TestCase):
    def setUp(self):
        self.fixture = adoption_fixtures.TestHelperAdoptionTests("runTest")
        self.fixture.include_future_graph = True
        self.addCleanup(self.fixture.doCleanups)
        original_policy = cohort_fixtures.HelperCohortTests.policy

        def four_task_policy(owner, plan):
            if plan.name.startswith("FEAT-001"):
                plan.write_text(plan.read_text() + "\n### TASK-004\n\n- Requirements: none\n"
                    "- Goal: consume the combined behavior\n- Depends on: TASK-003\n"
                    "- Write claims: exact: d.txt\n- Conflict domains: runtime:test-d\n"
                    "- Validation: verify task identifier\n- Done criteria: expected identifier is present\n"
                    "- Rollback or stop conditions: stop on changed scope\n")
                seed_validation(plan)
                checks = read(validation.plan_path(plan))
                checks["task_checks"]["TASK-004"] = copy.deepcopy(checks["task_checks"]["TASK-001"])
                write(validation.plan_path(plan), checks)
            else:
                plan.write_text(plan.read_text().replace("exact: d.txt", "exact: q.txt"))
            original_policy(owner, plan)
            policy = read(acceptance.policy_path(plan))
            policy["tasks"]["TASK-003"]["requires"] = ["TASK-001-content", "TASK-002-content"]
            policy["tasks"]["TASK-004"]["requires"] = ["TASK-003-content"]
            write(acceptance.policy_path(plan), policy)

        with mock.patch.object(cohort_fixtures.HelperCohortTests, "policy", four_task_policy):
            self.fixture.setUp()
        self.run, self.session = self.fixture.run, self.fixture.f.session

    def replacement(self, execution):
        coordinator = engine._load_coordinator(self.run, execution)
        original = Path(coordinator["plan_path"])
        text = original.read_text()
        blocks = dict(re.findall(r"(?ms)^### (TASK-\d+)\n(.*?)(?=^### TASK-|\Z)", text))
        mapping = {f"TASK-{n:03d}": f"TASK-{n + 4:03d}" for n in range(1, 5)}
        header = text.split("### TASK-001", 1)[0].replace("Plan v1", "Plan v2")
        historical = "".join("### " + task + "\n" + blocks[task] for task in ("TASK-001", "TASK-002"))
        fresh = "".join("### " + mapping[task] + "\n" + re.sub(
            r"TASK-\d+", lambda match: mapping[match[0]], blocks[task]) for task in mapping)
        path = original.with_name(execution + ".plan.v2.md")
        path.write_text(header + historical + fresh)
        path.with_suffix(".md.lock").write_text("locked\n")
        old_policy = read(acceptance.policy_path(original))
        policy = {**old_policy, "tasks": {task: copy.deepcopy(old_policy["tasks"][task])
                                          for task in ("TASK-001", "TASK-002")}}
        ids = {criterion["id"]: mapping[task] + "-" + criterion["id"]
               for task in mapping for criterion in old_policy["tasks"][task]["criteria"]}
        for task, new in mapping.items():
            row = copy.deepcopy(old_policy["tasks"][task])
            row["requires"] = [ids[value] for value in row["requires"]]
            for criterion in row["criteria"]:
                criterion["id"] = ids[criterion["id"]]
            policy["tasks"][new] = row
            self.assertEqual([item["check"] for item in row["criteria"]],
                             [item["check"] for item in old_policy["tasks"][task]["criteria"]])
        checks = read(validation.plan_path(original))
        checks["task_checks"] = {task: copy.deepcopy(checks["task_checks"][task])
                                 for task in ("TASK-001", "TASK-002")}
        old_checks = read(validation.plan_path(original))["task_checks"]
        checks["task_checks"].update({new: copy.deepcopy(old_checks[task]) for task, new in mapping.items()})
        write(acceptance.policy_path(path), policy)
        write(validation.plan_path(path), checks)
        return path, policy, checks, blocks, old_policy

    def finish(self, assignment):
        key = self.run, assignment["execution_id"], assignment["wave_id"], assignment["task_id"]
        native = "fresh-graph-" + "-".join(key[1:])
        engine.arm_task(*key, assignment["assignment_digest"], next_session_sha256=objectives.session_hash(native))
        engine.start_task(*key, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
        (Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]).write_text("RESULT = 1\n")
        self.assertEqual(acceptance.produce(engine.assignment_path(*key), native)["outcome"], "passed")
        from workflow_worker_results import ingest_result
        termination = self.run / "execution" / key[1] / "terminations" / (key[3] + "-fresh.json")
        write(termination, {"schema": "workflow/worker-termination-v1",
            "assignment_digest": assignment["assignment_digest"], "worker_session_hash": objectives.session_hash(native),
            "observer_session_hash": objectives.session_hash(self.session), "status": "terminated",
            "native_handle": native, "observation": "Synthetic native exit; actual Git and acceptance owners."})
        receipt = ingest_result(*key, self.fixture.f.result_payload(assignment), termination, self.session)
        engine.finish_task(*key, Path(receipt["receipt_path"]), "test: fresh original acceptance",
                           termination=termination, session_identity=self.session)
        engine.admit_task(*key, termination)

    def prepare_wave(self, execution, wave):
        # Refresh synthetic native capacity after the deliberately long repair
        # fixture; the actual host gate belongs to the foreground test runner.
        write(self.run / "host-capacity.json", capacity_fixture(self.run, 8))
        return engine.prepare_wave(self.run, execution, wave)

    def test_two_sealed_revisions_replan_fresh_original_acceptance_graphs(self):
        original = {path: path.read_bytes() for path in self.fixture.receipts.values()}
        original.update({path: path.read_bytes() for path in (self.run / "execution").glob("*/assignments/*/*.json")})
        sealed = {}
        for execution in ("FEAT-001", "FEAT-002"):
            prepared = self.fixture.prepare(execution)
            sealed[execution] = self.fixture.seal(prepared)
            self.assertEqual(read(engine.wave_path(self.run, execution, "WAVE-001"))["status"], "superseded")
        # Documentation outside the helper-adoption allowlist activates only
        # after both seals; ordinary plan settlement owns the new closure.
        identities = dict(impact._identity_files())
        reference, = [path for path in identities
                       if path.endswith("sdlc-prepare-execution/references/execution-plane.md")]
        identities[reference] = "e" * 64
        activated = mock.patch.object(impact, "_identity_files", return_value=identities)
        activated.start()
        self.addCleanup(activated.stop)
        historical = {path: path.read_bytes() for execution in sealed for path in [
            engine.wave_path(self.run, execution, "WAVE-001"),
            engine.task_path(self.run, execution, "WAVE-001", "TASK-001"),
            engine.task_path(self.run, execution, "WAVE-001", "TASK-002")]}
        for execution in sealed:
            path, policy, checks, blocks, old_policy = self.replacement(execution)
            before = engine.coordinator_path(self.run, execution).read_bytes()
            text = path.read_text()
            # An old never-started consumer still depends on retired authority.
            path.write_text(text.replace("### TASK-005\n",
                "### TASK-003\n" + blocks["TASK-003"] + "### TASK-005\n", 1))
            write(acceptance.policy_path(path), {**policy, "tasks": {
                **policy["tasks"], "TASK-003": old_policy["tasks"]["TASK-003"]}})
            write(validation.plan_path(path), {**checks, "task_checks": {
                **checks["task_checks"], "TASK-003": checks["task_checks"]["TASK-007"]}})
            with self.assertRaisesRegex(engine.ExecutionError, "superseded") as denied:
                replan_future(self.run, execution, path, None, session=self.session)
            self.assertEqual(denied.exception.code, "REPLAN_REQUIRED")
            self.assertEqual(engine.coordinator_path(self.run, execution).read_bytes(), before)
            path.write_text(text)
            write(validation.plan_path(path), checks)
            duplicate = copy.deepcopy(policy)
            duplicate["tasks"]["TASK-005"]["criteria"][0]["id"] = old_policy["tasks"]["TASK-001"]["criteria"][0]["id"]
            write(acceptance.policy_path(path), duplicate)
            with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "criterion IDs must be unique") as denied:
                replan_future(self.run, execution, path, None, session=self.session)
            self.assertEqual(denied.exception.code, "TASK_ACCEPTANCE_INVALID")
            self.assertEqual(engine.coordinator_path(self.run, execution).read_bytes(), before)
            write(acceptance.policy_path(path), policy)
            coordinator = replan_future(self.run, execution, path, None, session=self.session)
            self.assertEqual(coordinator["task_waves"], {"TASK-001": "WAVE-001", "TASK-002": "WAVE-001",
                "TASK-005": "WAVE-002", "TASK-006": "WAVE-002", "TASK-007": "WAVE-003", "TASK-008": "WAVE-004"})
        # Both epochs settle through normal replanning before any new allocation.
        for execution in sealed:
            assignments = self.prepare_wave(execution, "WAVE-002")
            self.assertEqual({item["task_id"] for item in assignments}, {"TASK-005", "TASK-006"})
            for assignment in assignments:
                self.assertEqual(assignment["base_head"], sealed[execution]["head"])
                basis = read(self.run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
                self.assertEqual(basis["identities"], identities)
                self.assertFalse((Path(assignment["worktree"]) / "candidate.bin").exists())
                self.finish(assignment)
            engine.integrate_wave(self.run, execution, "WAVE-002")
            complete_wave(self.run, execution, "WAVE-002", "Fresh original acceptance", session=self.session)
            dependent, = self.prepare_wave(execution, "WAVE-003")
            self.assertEqual(dependent["task_id"], "TASK-007")
            self.finish(dependent)
            engine.integrate_wave(self.run, execution, "WAVE-003")
            complete_wave(self.run, execution, "WAVE-003", "Fresh dependency acceptance", session=self.session)
            tail, = self.prepare_wave(execution, "WAVE-004")
            self.assertEqual(tail["task_id"], "TASK-008")
        self.assertEqual(original, {path: path.read_bytes() for path in original})
        self.assertEqual(historical, {path: path.read_bytes() for path in historical})


if __name__ == "__main__":
    unittest.main()
