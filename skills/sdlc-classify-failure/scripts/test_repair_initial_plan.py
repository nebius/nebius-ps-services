"""Initial plan obligation carry; pure state-machine cases use synthetic events."""

import copy
import hashlib
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import test_repair_control as fixtures

owner = fixtures.repair_control


class InitialPlanTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RepairControlTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.addCleanup(self.fixture.doCleanups)
        self.run = self.fixture.run_dir
        guard = mock.patch.object(owner, "_test_obligation_call", return_value=None)
        guard.start()
        self.addCleanup(guard.stop)

    def charge(self, kind, component, *, phase="sdlc-prepare-execution", lifecycle="unprepared"):
        payload = fixtures.failure_payload(proposed=kind, lifecycle=lifecycle, component=component,
                                  independent="A separate proven owner boundary failed before allocation.")
        payload["phase"] = phase
        event = self.fixture.record_event(payload)
        classification = self.fixture.classify(event)
        dispatch = owner.begin_remediation(self.run, "FEAT-001", classification["classification_id"],
            "localized", "Repair only " + component, "evidence/" + component + ".json")["attempt"]
        return event, classification, dispatch

    def nested(self):
        parent = self.charge("VALIDATION_DEFECT", "initial-capacity")
        child = self.charge("PLAN_DEFECT", "initial-mapping")
        helper = self.charge("VALIDATION_DEFECT", "initial-carry-owner")
        return parent, child, helper

    def complete(self, row):
        return owner.complete_remediation(self.run, "FEAT-001", row[2]["dispatch_id"],
                                          "succeeded", "evidence/" + row[0]["component"] + "-pass.json", 3)

    def test_nested_plan_repair_restores_initial_parent_with_all_eight_gates(self):
        parent, child, helper = self.nested()
        before = owner._load_control(self.run, "FEAT-001")
        self.assertEqual(parent[1]["invalidates"], [])
        self.assertEqual(len(child[1]["invalidates"]), 8)
        self.assertEqual(self.complete(helper)["resumed_dispatch_id"], child[2]["dispatch_id"])
        self.assertEqual(self.complete(child)["resumed_dispatch_id"], parent[2]["dispatch_id"])
        result = self.complete(parent)["control"]
        self.assertEqual(result["feature_dispatches"], 3)
        self.assertEqual(result["invalidations"], before["invalidations"])
        self.assertEqual(result["suspended_repairs"], [])
        self.assertEqual(len(result["revalidation"]["required"]), 8)
        self.assertEqual(result["revalidation"]["cursor"], 0)
        self.assertFalse(self.complete(child)["updated"])
        self.assertFalse(self.complete(parent)["updated"])

    def test_wrong_parent_or_child_route_and_failed_completion_do_not_restore(self):
        for mode in ("parent-phase", "parent-lifecycle", "child-kind", "child-phase", "failed"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                self.run = self.fixture.run_dir = Path(directory).resolve() / "run"
                parent = self.charge("VALIDATION_DEFECT", "capacity",
                    phase="sdlc-create-plan" if mode == "parent-phase" else "sdlc-prepare-execution",
                    lifecycle="waves_completed" if mode == "parent-lifecycle" else "unprepared")
                child = self.charge("SPEC_GAP" if mode == "child-kind" else "PLAN_DEFECT", "mapping",
                    phase="sdlc-create-plan" if mode == "child-phase" else "sdlc-prepare-execution")
                path = owner._control_path(self.run, "FEAT-001")
                before = path.read_bytes()
                if mode == "failed":
                    result = owner.complete_remediation(self.run, "FEAT-001", child[2]["dispatch_id"],
                        "failed_same_blocker", "evidence/still-fails.json")["control"]
                    self.assertEqual(len(result["suspended_repairs"]), 1)
                    self.assertNotEqual(result["current_classification_id"], parent[1]["classification_id"])
                else:
                    with self.assertRaises(owner.RepairControlError):
                        self.complete(child)
                    self.assertEqual(path.read_bytes(), before)

    def test_immutable_proof_rejects_mutation_missing_completion_and_unrelated_rows(self):
        import repair_initial_plan as carry
        parent, child, helper = self.nested()
        self.complete(helper)
        restored = self.complete(child)["control"]
        identity = restored["resumptions"][child[2]["dispatch_id"]]
        resumption = owner._load_resumption(self.run, "FEAT-001", identity)
        proof = resumption["source_continuation"]
        self.assertEqual(proof["schema"], carry.SCHEMA)
        for field, value in (("schema", "wrong"), ("parent_dispatch_id", "a" * 64),
                             ("child_dispatch_id", helper[2]["dispatch_id"]),
                             ("child_completion_sha256", "f" * 64), ("feature_dispatches", 4),
                             ("descendant_resumptions", []), ("dispatches", proof["dispatches"][:-1]),
                             ("invalidations", proof["invalidations"][:-1])):
            with self.subTest(field=field), self.assertRaises(owner.RepairControlError):
                owner._initial_plan_call("verify", self.run, "FEAT-001", {**proof, field: value})
        for value in (None, [], {}, {**proof, "extra": True}):
            with self.assertRaises(owner.RepairControlError):
                owner._initial_plan_call("verify", self.run, "FEAT-001", value)
        completion = owner._repair_root(self.run, "FEAT-001") / "completions" / (child[2]["dispatch_id"] + ".json")
        original = completion.read_bytes()
        completion.unlink()
        with self.assertRaises(owner.RepairControlError):
            owner._load_control(self.run, "FEAT-001")
        completion.write_bytes(original)
        self.assertEqual(owner._load_control(self.run, "FEAT-001"), restored)
        helper_completion = completion.with_name(helper[2]["dispatch_id"] + ".json")
        helper_original = helper_completion.read_bytes()
        changed_completion = owner._read_json(helper_completion)
        changed_completion["verification_reference"] = "evidence/unrelated-success.json"
        changed_completion["sha256"] = owner._digest({k: v for k, v in changed_completion.items() if k != "sha256"})
        owner._write_json_atomic(helper_completion, changed_completion)
        with self.assertRaises(owner.RepairControlError):
            owner._initial_plan_call("verify", self.run, "FEAT-001", proof)
        helper_completion.write_bytes(helper_original)
        with mock.patch.object(owner, "_load_control", side_effect=AssertionError("historical control recursion")):
            self.assertEqual(owner._initial_plan_call("verify", self.run, "FEAT-001", proof), proof)
        # Valid classifications from a later, unrelated child cannot be imported.
        unrelated = self.charge("PLAN_DEFECT", "later-mapping")
        changed = copy.deepcopy(proof)
        changed["invalidations"].extend({"event_id": unrelated[0]["event_id"],
            "classification_id": unrelated[1]["classification_id"], "surface": surface}
            for surface in unrelated[1]["invalidates"])
        with self.assertRaises(owner.RepairControlError):
            owner._initial_plan_call("verify", self.run, "FEAT-001", changed)
        self.assertEqual(owner._initial_plan_call("verify", self.run, "FEAT-001", proof), proof)
        for historical in (False, True):
            with self.subTest(historical=historical), self.assertRaises(owner.RepairControlError):
                owner._source_invalidation_continuation(self.run, "FEAT-001", parent[2]["dispatch_id"],
                    parent[1], changed["invalidations"], admitted=proof if historical else None,
                    historical=historical, control=restored)
        cursor = owner._new_revalidation(parent[1], parent[2]["dispatch_id"], source_continuation=proof)
        with self.assertRaises(owner.RepairControlError):
            owner._verify_revalidation_authority(self.run,
                {**restored, "invalidations": changed["invalidations"], "revalidation": cursor},
                cursor, require_current_gate=False)

    def test_completion_write_cuts_replay_without_recharge_or_changed_proof(self):
        for boundary in ("intent", "control", "journal"):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as directory:
                self.run = self.fixture.run_dir = Path(directory).resolve() / "run"
                parent, child, helper = self.nested()
                self.complete(helper)
                writer, journal = owner._write_json_atomic, owner._append_journal
                def fail_write(path, value):
                    if (boundary == "intent" and path.parent.name == "completions"
                            or boundary == "control" and path == owner._control_path(self.run, "FEAT-001")):
                        raise RuntimeError("test write cut")
                    return writer(path, value)
                def fail_journal(*args, **kwargs):
                    if args[2] == "remediation-completion-committed":
                        raise RuntimeError("test journal cut")
                    return journal(*args, **kwargs)
                name, target = ("_append_journal", fail_journal) if boundary == "journal" else ("_write_json_atomic", fail_write)
                with mock.patch.object(owner, name, side_effect=target), self.assertRaises(RuntimeError):
                    self.complete(child)
                restored = self.complete(child)["control"]
                self.assertEqual(restored["feature_dispatches"], 3)
                self.assertEqual(restored["current_classification_id"], parent[1]["classification_id"])
                self.assertFalse(self.complete(child)["updated"])
                self.assertEqual(len(self.complete(parent)["control"]["revalidation"]["required"]), 8)

    def test_cursor_archive_and_route_refresh_keep_initial_plan_history(self):
        parent, child, helper = self.nested()
        self.complete(helper)
        self.complete(child)
        current = self.complete(parent)["control"]
        previous = copy.deepcopy(current["revalidation"])
        routes = {**owner.REVALIDATION_ROUTES, "evaluation": "sdlc-evaluate-updated"}
        with mock.patch.object(owner, "REVALIDATION_ROUTES", routes):
            refreshed = owner.refresh_revalidation_routes(self.run, "FEAT-001", previous["cursor_id"],
                "evidence/new-route.json")["control"]
            self.assertEqual(refreshed["revalidation"]["source_continuation"], previous["source_continuation"])
            self.assertEqual(refreshed["feature_dispatches"], 3)
            self.charge("VALIDATION_DEFECT", "later-independent-owner")
            self.assertTrue(list((owner._repair_root(self.run, "FEAT-001") / "cursor-archives").glob("*.json")))
            owner._load_control(self.run, "FEAT-001")

    def test_all_eight_gates_remain_ordered_and_replay_after_parent_completion(self):
        parent, child, helper = self.nested()
        self.complete(helper)
        self.complete(child)
        control = self.complete(parent)["control"]
        fingerprints = {"requirements": fixtures.digest("2"), "design": fixtures.digest("3"), "plan": fixtures.digest("4")}
        with mock.patch.object(owner, "_current_revalidation_commit", return_value="b" * 40), \
                mock.patch.object(owner, "_current_fingerprints", return_value=fingerprints):
            wrong = fixtures.revalidation_payload(self.run, "implementation", 1)
            with self.assertRaises(owner.RepairControlError):
                owner.record_revalidation(self.run, wrong)
            for index, route in enumerate(control["revalidation"]["required"]):
                payload = fixtures.revalidation_payload(self.run, route["surface"], index)
                result = owner.record_revalidation(self.run, payload)["control"]
                self.assertEqual(result["revalidation"]["cursor"], index + 1)
            self.assertEqual(result["status"], "resolved")
            self.assertEqual(result["feature_dispatches"], 3)
            self.assertFalse(self.complete(parent)["updated"])

    def test_exact_resumption_and_parent_control_bounds_deny_before_completion_writes(self):
        for boundary in ("resumption", "parent-control"):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as directory:
                self.run = self.fixture.run_dir = Path(directory).resolve() / "run"
                parent, child, helper = self.nested()
                self.complete(helper)
                target = child
                if boundary == "parent-control":
                    self.complete(child)
                    target = parent
                control = owner._load_control(self.run, "FEAT-001")
                reference = "evidence/" + target[0]["component"] + "-pass.json"
                completion = owner._completion_record("FEAT-001", target[2]["dispatch_id"], "succeeded", reference, 3)
                proof = owner._source_invalidation_continuation(self.run, "FEAT-001", parent[2]["dispatch_id"],
                    parent[1], control["invalidations"], control=control,
                    prospective_completion=completion if boundary == "resumption" else None)
                projected = copy.deepcopy(control)
                attempt = projected["active_blocker"]["attempts"][-1]
                cursor = owner._new_revalidation(target[1], target[2]["dispatch_id"],
                    source_continuation=proof if boundary == "parent-control" else None)
                owner._apply_completion_result(projected, attempt, "succeeded", reference, 3, cursor)
                record = projected if boundary == "parent-control" else owner._resumption_projection(
                    self.run, projected, attempt, 3, initial_continuation=proof)[0]
                limit = len(owner._bounded_record(record)) - 1
                self.assertLess(len(owner._bounded_record(proof)), limit)
                self.assertLess(len(owner._bounded_record(completion)), limit)
                before = {str(p.relative_to(self.run)): p.read_bytes() for p in self.run.rglob("*") if p.is_file()}
                with mock.patch.object(owner, "MAX_REPAIR_RECORD_BYTES", limit), self.assertRaises(owner.RepairControlError):
                    self.complete(target)
                self.assertEqual({str(p.relative_to(self.run)): p.read_bytes() for p in self.run.rglob("*") if p.is_file()}, before)
                self.assertEqual(self.complete(target)["control"]["feature_dispatches"], 3)


class RealGitInitialPlanTests(unittest.TestCase):
    """Real preparation and immutable plans; failure-event observations are fixtures."""

    def test_mapping_failure_then_new_plan_preparation_and_normal_parent_completion(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
        from test_workflow_factory_program_revision import ProgramRevisionTests
        from test_workflow_fixture import prepare_execution
        from workflow_state import read, write
        from workflow_execution import ExecutionError
        from workflow_task_acceptance import SCHEMA, policy_path
        from workflow_validation import SCHEMA as VALIDATION, plan_path
        helper = ProgramRevisionTests()
        self.addCleanup(helper.doCleanups)
        fixture, *_ = helper.fixture(queue=False)
        run, execution = fixture.run_dir, "SLICE-001"
        old = run / "plans/SLICE-001.plan.v1.md"
        old.write_text(fixture.plan.read_text().replace("FEAT-001 Plan", "SLICE-001 Plan"))
        old.with_suffix(".md.lock").write_text("locked\n")
        check = {"kind": "command", "definition": {"id": "core-check", "argv": ["{python}", "-I", "-c", "assert True"],
            "execution_policy": {"observation_interval_seconds": 30, "deadline": None}, "environment_keys": []}}
        write(policy_path(old), {"schema": SCHEMA, "tasks": {"TASK-001": {"requires": [], "criteria": [{
            "id": "core-check", "purpose": "implementation", "disposition": "check", "reason": "Synthetic check",
            "prerequisite": None, "resolution_stage": None, "check": check}]}}})
        write(plan_path(old), {"schema": VALIDATION, "wave_checks": [check["definition"]],
            "final_checks": [check["definition"]], "task_checks": {"TASK-001": [check["definition"]]}})
        def charge(kind, component):
            payload = fixtures.failure_payload(proposed=kind, lifecycle="unprepared", component=component,
                independent="The initial owner and task mapping are separate failures.")
            payload.update(execution_id=execution, phase="sdlc-prepare-execution")
            event = owner.record_failure_event(run, payload)["event"]
            classified = owner.classify_failure(run, execution, event["event_id"])["classification"]
            return owner.begin_remediation(run, execution, classified["classification_id"], "localized",
                "Repair only " + component, "evidence/" + component + ".json")["attempt"]
        def complete(attempt):
            return owner.complete_remediation(run, execution, attempt["dispatch_id"], "succeeded",
                                              "evidence/original-prepare-v2-pass.json", 2)
        parent = charge("VALIDATION_DEFECT", "initial-owner")
        with self.assertRaises(ExecutionError) as denied:
            prepare_execution(run, fixture.project, execution, old, None, session=fixture.session)
        self.assertEqual(denied.exception.code, "PROGRAM_INVALID")
        self.assertIn("task mappings", str(denied.exception))
        self.assertFalse((run / "execution" / execution / "coordinator.json").exists())
        child = charge("PLAN_DEFECT", "missing-task-features")
        nested = charge("VALIDATION_DEFECT", "initial-plan-carry-owner")
        complete(nested)
        originals = {path: path.read_bytes() for path in (old, old.with_suffix(".md.lock"), policy_path(old), plan_path(old))}
        new = old.with_name("SLICE-001.plan.v2.md")
        new.write_text(old.read_text().replace("Plan v1", "Plan v2")
                       .replace("- Requirements: REQ-001", "- Requirements: REQ-001\n- Features: FEAT-001"))
        new.with_suffix(".md.lock").write_text("locked\n")
        shutil.copy2(policy_path(old), policy_path(new))
        shutil.copy2(plan_path(old), plan_path(new))
        prepared = prepare_execution(run, fixture.project, execution, new, None, session=fixture.session)
        self.assertEqual(prepared["plan_digest"], hashlib.sha256(new.read_bytes()).hexdigest())
        self.assertEqual(prepared["status"], "prepared")
        self.assertFalse(list((run / "execution" / execution / "assignments").glob("*.json")))
        self.assertEqual(complete(child)["resumed_dispatch_id"], parent["dispatch_id"])
        finished = complete(parent)["control"]
        self.assertEqual(finished["feature_dispatches"], 3)
        self.assertEqual(finished["suspended_repairs"], [])
        self.assertEqual(len(finished["revalidation"]["required"]), 8)
        self.assertEqual(finished["revalidation"]["cursor"], 0)
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)
        self.assertEqual(read(run / "execution" / execution / "coordinator.json"), prepared)
        self.assertFalse(complete(child)["updated"])
        self.assertFalse(complete(parent)["updated"])


if __name__ == "__main__":
    unittest.main()
