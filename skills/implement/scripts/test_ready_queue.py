#!/usr/bin/env python3
"""Deterministic queue contracts; no native worker or product acceptance proof."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


MODULE = Path(__file__).resolve().parents[1] / "assets/hooks/implement_ready_queue.py"
_spec = importlib.util.spec_from_file_location("ready_queue_under_test", MODULE)
queue = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(queue)

BASE = "b" * 40
OBJECTIVE = "c" * 64
PLAN = "d" * 64


def task_spec(identifier, **changes):
    """Accepted-reference fixture, with a distinct physical write lane by default."""
    value = {
        "id": identifier, "kind": "coding", "contract_ref": "docs/design.md#" + identifier,
        "contract_sha256": "e" * 64, "base_id": BASE, "inputs_sha256": "f" * 64,
        "depends_on": [], "read_keys": ["contract:accepted/interfaces"],
        "write_keys": ["checkout:" + identifier + "/src"], "lane": "lane:" + identifier,
        "priority": 50, "hold": None, "attempt_limit": None,
    }
    value.update(changes)
    return value


def put_payload(tasks):
    return {"objective_sha256": OBJECTIVE, "plan_sha256": PLAN,
            "prior_queue": None, "tasks": tasks}


def action_spec(identifier="refill", cause="scope_review"):
    return {"id": identifier, "cause": cause, "owner": "lead",
            "next_action_ref": "plan/remaining", "revisit_ref": "event/result",
            "evidence_ref": "evidence/preserved", "evidence_sha256": "d" * 64}


class ActionBoundTests(unittest.TestCase):
    def test_action_count_boundary_and_malformed_input_are_distinct(self):
        for count in (128, 129, 133):
            actions = [action_spec(f"action-{index}", "unknown") for index in range(count)]
            before = copy.deepcopy(actions)
            with self.subTest(count=count):
                if count == 128:
                    queue._actions(actions)
                else:
                    with self.assertRaisesRegex(queue.QueueError, "^action limit exceeded$"):
                        queue._actions(actions)
                self.assertEqual(actions, before)
        for malformed in (None, {}, "actions", ()):
            with self.subTest(malformed=type(malformed).__name__), self.assertRaisesRegex(
                queue.QueueError, "^invalid actions$"
            ):
                queue._actions(malformed)

    def test_resolution_bound_stays_at_128(self):
        for count in (128, 129, 133):
            payload = {"cycle_id": "a" * 32, "report_ref": "evidence/report",
                       "report_sha256": "b" * 64, "actions": [action_spec()], "units": [],
                       "resolved": [{"id": f"action-{index}", "evidence_ref": "evidence/resolved",
                                     "evidence_sha256": "c" * 64} for index in range(count)]}
            with self.subTest(count=count):
                if count == 128:
                    queue._orchestration_payload("close-cycle", payload)
                else:
                    with self.assertRaisesRegex(queue.QueueError, "^invalid resolutions$"):
                        queue._orchestration_payload("close-cycle", payload)


class QueueFixture(unittest.TestCase):
    def setUp(self):
        self.identity = {"root": "/fixture/workspace", "session_id": "primary"}
        self.epoch, self.generation = "1" * 32, "2" * 32
        self.now = 1000.0
        self.state = None
        self.sequence = 100

    def opaque(self):
        self.sequence += 1
        return f"{self.sequence:032x}"

    def request(self, operation, **payload):
        return {"request_id": self.opaque(), "operation": operation, "payload": payload}

    def apply(self, operation, **payload):
        return self.apply_request(self.request(operation, **payload))

    def apply_request(self, request, *, expected=None, adopted=None):
        revision = 0 if self.state is None else self.state["revision"]
        self.state, result = queue.apply(
            self.state, request, expected_revision=revision if expected is None else expected,
            identity=self.identity, epoch=self.epoch, generation=self.generation,
            now=self.now, token_factory=self.opaque, adopted=adopted,
        )
        return result

    def put(self, *tasks):
        return self.apply("put", **put_payload(list(tasks)))

    def reconcile(self, workers=(), *, native=True, limit_total=21, open_ids=None, **changes):
        self.now += 0.01  # A fresh native observation follows the preceding effect.
        value = {"observation_id": self.opaque(), "observed_at": self.now,
                 "complete": True, "base_id": BASE, "resources_ready": True,
                 "workers": list(workers)}
        value.update(changes)
        result = self.apply("reconcile", **value)
        if native:
            self.observe_native(limit_total=limit_total, open_ids=open_ids)
        return result

    def observe_native(self, *, limit_total=21, open_ids=None, **changes):
        roster = self.state["roster"]
        if open_ids is None and changes.get("complete", True):
            open_ids = ["lead", *(worker["id"] for worker in roster["workers"])]
        payload = {
            "roster_observation_id": roster["observation_id"], "observed_at": self.now,
            "complete": True, "limit_total": limit_total, "lead_id": "lead",
            "open_ids": open_ids, "evidence_ref": "evidence/native-inventory",
            "evidence_sha256": "8" * 64,
        }
        payload.update(changes)
        return self.apply("observe-native-capacity", **payload)

    def summary(self):
        return queue.summary(self.state, identity=self.identity, epoch=self.epoch,
                             generation=self.generation, now=self.now)

    def reject(self, operation, **payload):
        before = copy.deepcopy(self.state)
        with self.assertRaises(ValueError):
            self.apply(operation, **payload)
        self.assertEqual(self.state, before, "a rejected transition changed queue evidence")

    def propose(self, task_id, worker_id="worker-a"):
        claim = self.apply("claim", worker_id=None, task_id=task_id)
        self.apply("bind", task_id=task_id, token=claim["token"], worker_id=worker_id)
        self.reconcile([{"id": worker_id, "state": "quiescent"}])
        self.apply("settle", task_id=task_id, token=claim["token"], outcome="proposed",
                   evidence_ref="evidence/result", evidence_sha256="a" * 64,
                   quiescence_ref="evidence/joined", unlaunched=False)
        return claim

    def assign_planners(self, *task_ids):
        """Use the real frozen-backlog assignment owner before a planner launch."""
        self.apply("open-cycle", trigger="result", heartbeat_token=None,
                   backlog_ref="plan/backlog", backlog_sha256=PLAN,
                   eligible_areas=["area-" + task_id for task_id in task_ids],
                   unit_catalog=[{"id": "unit-a", "definition_sha256": "b" * 64}])
        for task_id in task_ids:
            self.apply("assign-planner", task_id=task_id, area_id="area-" + task_id,
                       unit_ids=["unit-a"], evidence_ref="evidence/assignment",
                       evidence_sha256="a" * 64)

    def accept(self, task_id):
        return self.apply("accept", task_id=task_id, base_id=BASE,
                          evidence_ref="evidence/accepted", evidence_sha256="9" * 64)


class PlannerAssignmentTests(QueueFixture):
    def test_unassigned_planner_cannot_reserve_spawn_or_reused_handle(self):
        for worker_id in (None, "idle"):
            with self.subTest(worker_id=worker_id):
                self.setUp()
                self.put(task_spec("plan", kind="planning"))
                self.reconcile([{"id": "idle", "state": "quiescent"}])
                request = self.request("claim", task_id="plan", worker_id=worker_id)
                before = copy.deepcopy(self.state)
                with patch.object(self, "opaque", wraps=self.opaque) as mint:
                    with self.assertRaisesRegex(queue.QueueError, "^task is not ready$"):
                        self.apply_request(request)
                    mint.assert_not_called()
                self.assertEqual(self.state, before)

    def test_unassigned_planner_is_not_advertised_for_dispatch(self):
        self.put(task_spec("plan", kind="planning"))
        self.reconcile()
        before = copy.deepcopy(self.state)
        view = self.summary()
        self.assertEqual(view["dispatchable_by_pool"]["planning"], [])
        self.assertEqual(view["tasks"][0]["launch_reason"], "planner_assignment_required")
        self.assertEqual(self.state, before)

    def test_assignment_for_other_task_does_not_authorize_planner(self):
        self.put(task_spec("assigned", kind="planning"), task_spec("missing", kind="planning"))
        self.reconcile()
        self.assign_planners("assigned")
        self.reject("claim", task_id="missing", worker_id=None)
        self.assertEqual(self.summary()["dispatchable_by_pool"]["planning"], ["assigned"])

    def test_assigned_planner_finishes_submission_acceptance_and_decision(self):
        self.put(task_spec("plan", kind="planning", attempt_limit=2))
        self.reconcile()
        self.assign_planners("plan")
        assigned = copy.deepcopy(self.state["receipts"])
        claim = self.propose("plan")
        self.reject("accept", task_id="plan", base_id=BASE,
                    evidence_ref="evidence/accepted", evidence_sha256="9" * 64)
        submitted = self.request("submit-plan", task_id="plan", token=claim["token"],
                                 contracts=[], blockers=[action_spec("remaining", "dependency")])
        self.apply_request(submitted)
        self.accept("plan")
        self.apply("decide-plan", proposal_id=submitted["request_id"], decision="accept",
                   evidence_ref="evidence/decision", evidence_sha256="a" * 64)
        self.assertEqual(self.state["tasks"]["plan"]["state"], "accepted")
        self.assertEqual(len(self.state["tasks"]["plan"]["attempts"]), 1)
        self.assertEqual(self.state["tasks"]["plan"]["spec"]["attempt_limit"], 2)
        self.assertEqual(self.state["receipts"][:len(assigned)], assigned)

    def test_unassigned_replan_remains_recoverable_before_new_launch(self):
        spec = task_spec("plan", kind="planning", attempt_limit=2)
        self.put(spec)
        self.reconcile()
        prior = copy.deepcopy(self.state["receipts"])
        self.apply("replan", task_id="plan", reason_ref="evidence/reconcile", spec=spec)
        self.reject("claim", task_id="plan", worker_id=None)
        self.assign_planners("plan")
        claim = self.apply("claim", task_id="plan", worker_id=None)
        self.assertTrue(claim["dispatch_allowed"])
        self.assertEqual(self.state["receipts"][:len(prior)], prior)

    def test_coding_and_review_claims_do_not_require_planner_assignment(self):
        self.put(task_spec("code"), task_spec("review", kind="review"))
        self.reconcile()
        for task_id in ("code", "review"):
            claim = self.propose(task_id, worker_id="worker-" + task_id)
            self.assertTrue(claim["dispatch_allowed"])
            self.accept(task_id)

    def test_assignment_keeps_area_exclusivity_and_cumulative_attempt_budget(self):
        self.put(task_spec("first", kind="planning", attempt_limit=1),
                 task_spec("second", kind="planning"))
        self.reconcile()
        self.assign_planners("first")
        self.reject("assign-planner", task_id="second", area_id="area-first",
                    unit_ids=["unit-a"], evidence_ref="evidence/assignment", evidence_sha256="a" * 64)
        self.reject("assign-planner", task_id="first", area_id="area-first",
                    unit_ids=["unit-a"], evidence_ref="evidence/assignment", evidence_sha256="a" * 64)
        claim = self.apply("claim", task_id="first", worker_id=None)
        self.reconcile()
        self.apply("settle", task_id="first", token=claim["token"], outcome="cancelled",
                   evidence_ref="evidence/unlaunched", evidence_sha256="a" * 64,
                   quiescence_ref="evidence/joined", unlaunched=True)
        attempt = copy.deepcopy(self.state["tasks"]["first"]["attempts"][0])
        self.apply("retry", task_id="first", reason_ref="evidence/retry")
        self.reject("claim", task_id="first", worker_id=None)
        self.assertEqual(self.state["tasks"]["first"]["attempts"], [attempt])
        self.assertEqual(self.summary()["tasks"][0]["readiness_reason"], "attempt_budget")


class CoordinationTests(QueueFixture):
    def debt(self):
        return queue.coordination_status(self.state, identity=self.identity, epoch=self.epoch,
                                         generation=self.generation, now=self.now)

    def test_advisory_reuses_one_snapshot_storage_accounting(self):
        self.put(task_spec("code"))
        self.reconcile()
        before = copy.deepcopy(self.state)
        expected = self.summary()
        with patch.object(queue, "_storage_budget", wraps=queue._storage_budget) as account:
            observed = self.debt()
        self.assertEqual(account.call_count, 1)
        self.assertEqual(observed["counts"]["dispatch"], expected["counts"]["dispatchable_total"])
        self.assertEqual(self.state, before)

    def test_new_result_old_debt_and_independent_dispatch_share_advisory(self):
        self.put(task_spec("a-historical"), task_spec("z-returned"), task_spec("ready"))
        self.reconcile()
        self.propose("a-historical", "old-worker")
        self.propose("z-returned", "new-worker")
        actions = self.debt()["next_actions"]
        self.assertEqual(actions[:2], [{"task_id": "z-returned", "operation": "accept"},
                                       {"task_id": "ready", "operation": "claim"}])
        self.assertIn({"task_id": "a-historical", "operation": "accept"}, actions)
        self.assertEqual(self.debt()["counts"]["decide"], 2)

    def test_prelaunch_idle_observation_is_not_returned_work(self):
        self.put(task_spec("code"))
        self.reconcile([{"id": "reused", "state": "quiescent"}])
        claim = self.apply("claim", task_id="code", worker_id="reused")
        self.apply("bind", task_id="code", token=claim["token"], worker_id="reused")
        self.now += 0.01
        self.assertEqual(self.debt()["counts"]["settle"], 0)
        self.reconcile([{"id": "reused", "state": "active"}])
        self.assertEqual(self.debt()["counts"]["settle"], 0)
        self.reconcile([{"id": "reused", "state": "quiescent"}])
        self.assertEqual(self.debt()["counts"]["settle"], 1)
        self.assertEqual(self.debt()["next_actions"][0], {"task_id": "code", "operation": "settle"})

    def test_derived_debt_is_pure_bounded_and_reconciliation_is_not_idle_capacity(self):
        self.put(task_spec("code"))
        before = copy.deepcopy(self.state)
        stale = self.debt()
        self.assertEqual(stale["counts"], {"reconcile": 1, "settle": 0, "decide": 0, "dispatch": 0, "plan": 0,
                                          "unblock": 0, "lead": 0})
        self.assertEqual(self.state, before)
        self.reconcile()
        self.assertEqual(self.debt()["counts"]["dispatch"], 1)
        self.now += 61
        self.assertEqual(self.debt(), stale)
        self.assertLess(len(json.dumps(self.debt())), 256)
        self.assertNotIn("docs/design", json.dumps(self.debt()))

    def test_returned_bound_worker_and_proposed_result_remain_debt_until_accepted(self):
        self.put(task_spec("code"))
        self.reconcile()
        claim = self.apply("claim", task_id="code", worker_id=None)
        self.apply("bind", task_id="code", token=claim["token"], worker_id="worker")
        self.reconcile([{"id": "worker", "state": "active"}])
        self.assertFalse(any(self.debt()["counts"].values()))
        self.reconcile([{"id": "worker", "state": "quiescent"}])
        self.assertEqual(self.debt()["counts"]["settle"], 1)
        self.apply("settle", task_id="code", token=claim["token"], outcome="proposed",
                   evidence_ref="evidence/result", evidence_sha256="a" * 64,
                   quiescence_ref="evidence/joined", unlaunched=False)
        self.assertEqual(self.debt()["counts"]["settle"], 0)
        self.assertEqual(self.debt()["counts"]["decide"], 1)
        self.accept("code")
        self.assertFalse(any(self.debt()["counts"].values()))

    def test_native_uncertainty_and_sealed_queue_cannot_dispatch(self):
        self.put(task_spec("code"))
        self.reconcile(native=False)
        self.assertEqual(self.debt()["counts"]["reconcile"], 1)
        self.assertEqual(self.debt()["counts"]["dispatch"], 0)
        self.observe_native(open_ids=["lead", "untracked"])
        self.assertEqual(self.debt()["counts"]["reconcile"], 1)
        self.apply("seal", handoff_ref="evidence/handoff")
        self.assertFalse(any(self.debt()["counts"].values()))

    def test_changed_obligation_with_same_count_changes_fingerprint(self):
        self.put(task_spec("one"))
        self.reconcile()
        before = self.debt()
        self.apply("replan", task_id="one", reason_ref="evidence/hold", spec=task_spec("one", hold="input"))
        self.put(task_spec("two"))
        self.assertEqual(self.debt()["counts"]["dispatch"], before["counts"]["dispatch"])
        self.assertEqual(self.debt()["counts"]["unblock"], 1)
        self.assertNotEqual(self.debt()["fingerprint"], before["fingerprint"])

    def test_held_and_retired_dependency_debt_is_advisory_and_cause_sensitive(self):
        self.put(task_spec("obsolete"), task_spec("dependent", depends_on=["obsolete"]),
                 task_spec("held", hold="input"), task_spec("review", kind="review", hold="input"))
        self.reconcile()
        self.apply("retire", task_id="obsolete", evidence_ref="evidence/obsolete", evidence_sha256="7" * 64)
        before = copy.deepcopy(self.state)
        debt = self.debt()
        self.assertEqual(debt["counts"]["unblock"], 2)
        self.assertEqual(debt["next_actions"], [
            {"task_id": "task:dependent", "operation": "revisit-blocker"},
            {"task_id": "task:held", "operation": "revisit-blocker"}])
        self.assertEqual(self.state, before)
        self.assertEqual(self.summary()["ready_ids"], [])
        self.reject("claim", task_id="held", worker_id=None)
        self.reject("claim", task_id="dependent", worker_id=None)
        self.reconcile()
        self.assertEqual(self.debt(), debt)
        self.apply("replan", task_id="held", reason_ref="evidence/new-cause", spec=task_spec("held", hold="dependency"))
        changed = self.debt()
        self.assertEqual(changed["counts"], debt["counts"])
        self.assertNotEqual(changed["fingerprint"], debt["fingerprint"])
        self.apply("retire", task_id="held", evidence_ref="evidence/obsolete", evidence_sha256="7" * 64)
        self.assertEqual(self.debt()["counts"]["unblock"], 1)
        self.apply("replan", task_id="dependent", reason_ref="evidence/new-contract", spec=task_spec("dependent"))
        self.assertEqual(self.debt()["counts"]["unblock"], 0)
        self.assertEqual(self.debt()["counts"]["dispatch"], 1)

    def test_unblock_requires_fresh_complete_context_and_ready_shortfall(self):
        self.put(task_spec("held", hold="input"), *(task_spec(f"code-{i}") for i in range(10)))
        self.reconcile()
        self.assertEqual(self.debt()["counts"]["unblock"], 0)
        claim = self.apply("claim", task_id="code-0", worker_id=None)
        self.assertEqual(self.debt()["counts"]["unblock"], 1)
        self.now += 61
        self.assertEqual(self.debt()["counts"]["reconcile"], 1)
        self.assertEqual(self.debt()["counts"]["unblock"], 0)
        self.reconcile(native=False)
        self.assertEqual(self.debt()["counts"]["unblock"], 0)
        self.observe_native(open_ids=["lead"])
        self.assertEqual(self.debt()["counts"]["unblock"], 1)
        self.apply("settle", task_id="code-0", token=claim["token"], outcome="cancelled",
                   evidence_ref="evidence/cancel", evidence_sha256="8" * 64,
                   quiescence_ref="evidence/never-launched", unlaunched=True)
        self.apply("seal", handoff_ref="evidence/handoff")
        self.assertFalse(any(self.debt()["counts"].values()))


class ReadyQueueTests(QueueFixture):
    def test_action_consolidation_keeps_resolutions_and_pinned_successor_obligations(self):
        self.put()

        def open_cycle():
            request = self.request("open-cycle", trigger="result", heartbeat_token=None,
                                   backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                   eligible_areas=[], unit_catalog=[])
            self.apply_request(request)
            self.reconcile()
            return request["request_id"]

        first = open_cycle()
        self.apply("close-cycle", cycle_id=first, report_ref="evidence/report", report_sha256="d" * 64,
                   actions=[action_spec(), action_spec("duplicate-a", "unknown"),
                            action_spec("duplicate-b", "unknown")], resolved=[], units=[])
        second = open_cycle()
        evidence = {"old_ids": ["duplicate-a", "duplicate-b"], "successor_id": "combined",
                    "unfinished_requirements": ["verify-input", "review-output"]}
        successor = action_spec("combined", "unknown")
        successor.update(evidence_ref="evidence/consolidation", evidence_sha256=queue.digest(evidence))
        payload = {"cycle_id": second, "report_ref": "evidence/report-next",
                   "report_sha256": "e" * 64, "actions": [action_spec(), successor], "units": []}
        self.reject("close-cycle", **payload, resolved=[])
        resolved = [{"id": identifier, "evidence_ref": successor["evidence_ref"],
                     "evidence_sha256": successor["evidence_sha256"]} for identifier in evidence["old_ids"]]
        result = self.apply("close-cycle", **payload, resolved=resolved)
        self.assertEqual(result["payload"]["resolved"], resolved)
        self.assertEqual(result["payload"]["actions"], payload["actions"])
        self.assertEqual(result["payload"]["actions"][1]["evidence_sha256"], queue.digest(evidence))
        self.assertEqual(result["status"], "orchestration_recorded")

    def test_ten_ready_coding_tasks_do_not_count_reviews_holds_or_running_work(self):
        tasks = [task_spec(f"code-{index:02d}") for index in range(10)]
        tasks.extend((task_spec("review", kind="review", write_keys=[]),
                      task_spec("planning", kind="planning", write_keys=[]),
                      task_spec("held", hold="missing-contract"),
                      task_spec("stale", base_id="a" * 40)))
        self.put(*tasks)
        self.reconcile()
        summary = self.summary()
        self.assertEqual(set(summary["ready_ids"]), {task["id"] for task in tasks[:10]})
        self.assertEqual(summary["shortfall"], 0)
        self.apply("claim", worker_id=None, task_id="code-00")
        summary = self.summary()
        self.assertNotIn("code-00", summary["ready_ids"])
        self.assertEqual(summary["shortfall"], 1)

    def test_readiness_requires_accepted_dependencies_not_a_finished_worker(self):
        self.put(task_spec("contract"), task_spec("consumer", depends_on=["contract"]))
        self.reconcile()
        self.assertEqual(self.summary()["ready_ids"], ["contract"])
        self.propose("contract")
        self.assertNotIn("consumer", self.summary()["ready_ids"])
        self.reject("claim", worker_id=None, task_id="consumer")
        self.accept("contract")
        self.assertIn("consumer", self.summary()["ready_ids"])
        self.apply("claim", worker_id=None, task_id="consumer")
        self.reject("retry", task_id="contract", reason_ref="evidence/reconsider")

    def test_missing_duplicate_and_cyclic_dependencies_are_rejected_atomically(self):
        self.put(task_spec("kept"))
        for tasks in (
            [task_spec("missing", depends_on=["absent"])],
            [task_spec("self", depends_on=["self"])],
            [task_spec("a", depends_on=["b"]), task_spec("b", depends_on=["a"])],
            [task_spec("a", depends_on=["kept", "kept"])],
            [task_spec("duplicate"), task_spec("duplicate")],
        ):
            with self.subTest(ids=[task["id"] for task in tasks]):
                self.reject("put", **put_payload(tasks))

    def test_hierarchical_write_conflicts_hold_descendants_but_allow_shared_reads(self):
        self.put(task_spec("directory", write_keys=["checkout:main/src"]),
                 task_spec("file", write_keys=["checkout:main/src/module.py"]),
                 task_spec("reader", kind="review", read_keys=["checkout:main/src/module.py"], write_keys=[]),
                 task_spec("independent", write_keys=["checkout:other/src"]))
        self.reconcile()
        self.apply("claim", worker_id=None, task_id="directory")
        self.reject("claim", worker_id=None, task_id="file")
        self.reject("claim", worker_id=None, task_id="reader")
        self.apply("claim", worker_id=None, task_id="independent")
        self.assertEqual(self.summary()["capacity_used"], 2)

    def test_compatible_dispatchable_set_preserves_ready_buffer_and_priority(self):
        self.put(task_spec("later", priority=20, write_keys=["resource:shared/output"]),
                 task_spec("earlier", priority=90, write_keys=["resource:shared"]),
                 task_spec("read-one", read_keys=["input:frozen"]),
                 task_spec("read-two", read_keys=["input:frozen"]))
        self.reconcile()
        view = self.summary()
        self.assertEqual(view["ready_ids"], ["earlier", "read-one", "read-two", "later"])
        self.assertEqual(view["dispatchable_ids"], ["earlier", "read-one", "read-two"])
        self.assertEqual(view["counts"]["ready_coding"], 4)
        self.assertEqual(self.summary(), view)
        # A batch projection is not authorization: another individually eligible
        # task can still win the next atomic claim when nothing is held.
        self.apply("claim", worker_id=None, task_id="later")
        self.reject("claim", worker_id=None, task_id="earlier")

    def test_ten_serial_tasks_are_ready_but_only_one_is_dispatchable(self):
        self.put(*(task_spec(f"serial-{i:02d}", write_keys=["dispatch:serial"]) for i in range(10)))
        self.reconcile()
        view = self.summary()
        self.assertEqual(view["counts"]["planned_coding"], 10)
        self.assertEqual(view["counts"]["ready_coding"], 10)
        self.assertEqual(view["counts"]["dispatchable_coding"], 1)
        self.assertEqual(view["dispatchable_ids"], ["serial-00"])
        self.assertEqual(view["shortfall"], 0)
        self.assertTrue(all(row["ready"] and row["execution_mode"] == "serial" for row in view["tasks"]))
        self.assertEqual(view["tasks"][1]["launch_reason"], "queued_conflict")

    def test_ten_parallel_tasks_use_only_actual_free_slots(self):
        self.put(*(task_spec(f"parallel-{i:02d}") for i in range(10)))
        self.reconcile(limit_total=9)
        view = self.summary()
        self.assertEqual(view["counts"]["ready_coding"], 10)
        self.assertEqual(view["counts"]["dispatchable_coding"], 8)
        self.assertEqual(view["tasks"][8]["launch_reason"], "batch_native_capacity")
        self.reconcile(limit_total=8)
        self.assertEqual(self.summary()["counts"]["dispatchable_coding"], 7)
        self.assertEqual(self.summary()["counts"]["ready_coding"], 10)

    def test_dependency_chain_and_fork_are_planned_until_accepted(self):
        self.put(task_spec("plan", kind="planning"),
                 task_spec("first", depends_on=["plan"]),
                 task_spec("fork", depends_on=["plan"]),
                 task_spec("last", depends_on=["first", "fork"]))
        self.reconcile()
        view = self.summary()
        self.assertEqual(view["counts"]["planned_coding"], 3)
        self.assertEqual(view["counts"]["ready_coding"], 0)
        self.assertEqual(view["eligible_ids"], [])
        details = {row["id"]: row for row in view["tasks"]}
        self.assertEqual(details["last"]["waiting_for"], ["first", "fork"])
        self.assertEqual(details["last"]["readiness_reason"], "dependency_unaccepted")
        self.apply("open-cycle", trigger="result", heartbeat_token=None,
                   backlog_ref="plan/backlog", backlog_sha256=PLAN,
                   eligible_areas=["dependency-contract"],
                   unit_catalog=[{"id": "unit-a", "definition_sha256": "b" * 64}])
        self.apply("assign-planner", task_id="plan", area_id="dependency-contract",
                   unit_ids=["unit-a"], evidence_ref="evidence/assignment",
                   evidence_sha256="a" * 64)
        self.assertEqual(self.summary()["eligible_ids"], ["plan"])
        claim = self.propose("plan")
        self.assertEqual(self.summary()["counts"]["ready_coding"], 0)
        self.reject("accept", task_id="plan", base_id=BASE,
                    evidence_ref="evidence/accepted", evidence_sha256="9" * 64)
        self.apply("submit-plan", task_id="plan", token=claim["token"], contracts=[],
                   blockers=[{"id": "remaining-contract", "cause": "dependency", "owner": "lead",
                              "next_action_ref": "plan/remaining", "revisit_ref": "next-cycle",
                              "evidence_ref": "evidence/result", "evidence_sha256": "a" * 64}])
        self.accept("plan")
        self.assertEqual(self.summary()["ready_ids"], ["first", "fork"])

    def test_active_resource_conflict_does_not_remove_intrinsic_readiness(self):
        self.put(task_spec("owner", write_keys=["checkout:shared/src"]),
                 task_spec("waiting", write_keys=["checkout:shared/src/file.py"]),
                 task_spec("unrelated"))
        self.reconcile()
        self.apply("claim", worker_id=None, task_id="owner")
        view = self.summary()
        self.assertEqual(view["counts"]["planned_coding"], 2)
        self.assertEqual(view["counts"]["ready_coding"], 2)
        self.assertEqual(view["dispatchable_ids"], ["unrelated"])
        detail = next(row for row in view["tasks"] if row["id"] == "waiting")
        self.assertTrue(detail["ready"])
        self.assertFalse(detail["dispatchable"])
        self.assertIsNone(detail["readiness_reason"])
        self.assertEqual(detail["launch_reason"], "conflict")
        self.assertEqual(detail["conflicting_tasks"], ["owner"])

    def test_global_admission_gates_do_not_erase_the_ready_buffer(self):
        self.put(*(task_spec(f"code-{i}") for i in range(10)))
        cases = [([], {"resources_ready": False}, "resources_unavailable"),
                 ([{"id": "unknown", "state": "unknown"}], {}, "worker_unknown"),
                 ([{"id": "unknown", "state": "quiescent"},
                   {"id": "unassigned-active", "state": "active"}], {}, "worker_unknown")]
        for workers, changes, reason in cases:
            with self.subTest(reason=reason):
                self.reconcile(workers, **changes)
                view = self.summary()
                self.assertEqual(view["counts"]["ready_coding"], 10)
                self.assertEqual(view["counts"]["dispatchable_coding"], 0)
                self.assertTrue(view["tasks"][0]["ready"])
                self.assertFalse(view["tasks"][0]["dispatchable"])
                self.assertEqual(view["tasks"][0]["launch_reason"], reason)
                self.assertEqual(len(view["eligible_ids"]), 10)
                self.reject("claim", worker_id=None, task_id="code-0")

    def test_stale_generation_and_sealed_readiness_are_unknown_not_zero(self):
        self.put(task_spec("coding"), task_spec("planning", kind="planning"))
        self.reconcile()
        self.now += 61
        for mode in ("stale", "generation", "sealed"):
            if mode == "generation":
                self.generation = "3" * 32
            if mode == "sealed":
                self.reconcile()
                self.apply("seal", handoff_ref="evidence/transfer")
            with self.subTest(mode=mode):
                view = self.summary()
                self.assertEqual(view["counts"]["planned_coding"], 1)
                self.assertIsNone(view["counts"]["ready_coding"])
                self.assertIsNone(view["counts"]["dispatchable_coding"])
                self.assertIsNone(view["shortfall"])
                self.assertEqual(view["ready_ids"], [])
                self.assertEqual(view["dispatchable_ids"], [])
                self.assertTrue(all(row["ready"] is None and row["dispatchable"] is None for row in view["tasks"]))

    def test_serial_claims_exclude_held_work_in_either_order(self):
        for first, second in (("serial", "parallel"), ("parallel", "serial")):
            with self.subTest(first=first):
                self.setUp()
                self.put(task_spec("serial", write_keys=["DISPATCH:SeRiAl"]), task_spec("parallel"))
                self.reconcile()
                self.apply("claim", worker_id=None, task_id=first)
                before = copy.deepcopy(self.state)
                view = self.summary()
                self.assertEqual(view["counts"]["ready_coding"], 1)
                self.assertEqual(view["counts"]["dispatchable_coding"], 0)
                self.reject("claim", worker_id=None, task_id=second)
                self.assertEqual(self.state, before)

    def test_serial_waits_for_unbound_external_workers_and_reviewers(self):
        self.put(task_spec("serial", write_keys=["dispatch:serial"]), task_spec("parallel"))
        self.reconcile([{"id": "unbound-reviewer", "state": "active"}])
        view = self.summary()
        serial = next(row for row in view["tasks"] if row["id"] == "serial")
        self.assertTrue(serial["ready"])
        self.assertEqual(serial["launch_reason"], "worker_unknown")
        self.assertEqual(serial["conflicting_tasks"], [])
        self.reject("claim", worker_id=None, task_id="serial")
        self.reconcile([{"id": "unbound-reviewer", "state": "quiescent"}])
        self.apply("claim", worker_id=None, task_id="serial")
        self.reject("claim", worker_id=None, task_id="parallel")

    def test_unknown_attempt_keeps_existing_parallel_accounting_but_blocks_serial(self):
        self.put(task_spec("old"), task_spec("parallel"),
                 task_spec("serial", write_keys=["dispatch:serial"]))
        self.reconcile()
        self.apply("claim", worker_id=None, task_id="old")
        self.generation = "3" * 32
        self.reconcile()
        self.assertEqual(self.state["tasks"]["old"]["state"], "unknown")
        self.assertEqual(self.summary()["capacity_used"], 1)
        self.reject("claim", worker_id=None, task_id="serial")
        self.apply("claim", worker_id=None, task_id="parallel")

    def test_serial_namespace_has_only_one_write_declaration_form(self):
        invalid = [
            {"read_keys": ["dispatch:serial"]}, {"read_keys": ["DISPATCH:SERIAL"]},
            {"lane": "dispatch:serial"}, {"write_keys": ["dispatch:parallel"]},
            {"write_keys": ["dispatch:serial/child"]}, {"write_keys": ["dispatch:serial/"]},
            {"write_keys": ["Dispatch:other"]},
            {"write_keys": ["dispatch:\u017ferial"]},
            {"write_keys": ["dispatch:serial", "DISPATCH:SERIAL"]},
        ]
        self.put(task_spec("kept"))
        for change in invalid:
            with self.subTest(change=change):
                self.reject("put", **put_payload([task_spec("bad", **change)]))
        self.put(task_spec("serial", write_keys=["Dispatch:SERIAL"]))
        self.reconcile()
        self.assertEqual(next(row for row in self.summary()["tasks"] if row["id"] == "serial")["execution_mode"], "serial")

    def test_details_and_id_lists_are_bounded_with_exact_counts_and_no_mutation(self):
        dependencies = [f"dependency-{i:02d}" for i in range(40)]
        self.put(*(task_spec(name, kind="planning") for name in dependencies),
                 *(task_spec(f"code-{i:02d}") for i in range(40)),
                 task_spec("waiting", depends_on=dependencies, priority=100))
        self.reconcile()
        self.assign_planners(*dependencies)
        before = copy.deepcopy(self.state)
        view = self.summary()
        self.assertEqual(view["counts"]["planned_coding"], 41)
        self.assertEqual(view["counts"]["ready_coding"], 40)
        self.assertEqual(view["counts"]["dispatchable_coding"], 16)
        self.assertEqual(view["counts"]["eligible"], 80)
        self.assertEqual(len(view["tasks"]), 32)
        self.assertEqual(len(view["ready_ids"]), 32)
        self.assertEqual(len(view["eligible_ids"]), 32)
        self.assertTrue(view["tasks_truncated"] and view["ready_ids_truncated"] and view["eligible_ids_truncated"])
        self.assertFalse(view["dispatchable_ids_truncated"])
        waiting = view["tasks"][0]
        self.assertEqual(waiting["waiting_for_count"], 40)
        self.assertEqual(len(waiting["waiting_for"]), 32)
        self.assertTrue(waiting["waiting_for_truncated"])
        self.assertEqual(self.state, before)
        forbidden = ("contract_ref", "inputs_sha256", "contract_sha256", "token", "evidence_ref")
        self.assertTrue(all(name not in json.dumps(view) for name in forbidden))
        # Returned lists are detached projections, not aliases into the queue.
        waiting["waiting_for"].clear()
        view["ready_ids"].clear()
        self.assertEqual(self.state, before)

    def test_noncanonical_conflict_aliases_and_unpinned_inputs_are_rejected(self):
        for key in ("checkout:/absolute", "checkout:src/../private", "checkout:src//file",
                    "checkout:src/./file", "checkout:src/", "checkout:src\\file"):
            with self.subTest(key=key):
                self.reject("put", **put_payload([task_spec("bad", write_keys=[key])]))
        for changes in ({"inputs_sha256": ""}, {"contract_sha256": "z" * 64},
                        {"base_id": "HEAD"}, {"priority": True}, {"attempt_limit": 0}):
            with self.subTest(changes=changes):
                self.reject("put", **put_payload([task_spec("bad", **changes)]))

    def test_cap_counts_reviewers_and_unacknowledged_reservations(self):
        self.put(*(task_spec(f"code-{index}") for index in range(16)),
                 task_spec("review", kind="review", write_keys=[]))
        self.reconcile()
        for index in range(15):
            self.apply("claim", worker_id=None, task_id=f"code-{index}")
        self.apply("claim", worker_id=None, task_id="review")
        self.assertEqual(self.summary()["capacity_used"], 16)
        self.assertEqual(self.summary()["pools"]["implementation"]["charged"], 16)
        self.reject("claim", worker_id=None, task_id="code-15")
        self.assertGreater(self.summary()["shortfall"], 0)

    def test_bound_handle_deduplication_and_quiescent_settlement_free_capacity(self):
        self.put(task_spec("one"), task_spec("two"),
                 *(task_spec(f"peer-{index}") for index in range(15)))
        self.reconcile()
        for index in range(15):
            self.apply("claim", worker_id=None, task_id=f"peer-{index}")
        claim = self.apply("claim", worker_id=None, task_id="one")
        self.apply("bind", task_id="one", token=claim["token"], worker_id="worker")
        self.reconcile([{"id": "worker", "state": "active"}])
        self.assertEqual(self.summary()["capacity_used"], 16)
        self.assertEqual(self.summary()["native_capacity"]["charged"], 17)
        self.reject("claim", worker_id=None, task_id="two")
        self.reconcile([{"id": "worker", "state": "quiescent"}])
        self.assertEqual(self.summary()["capacity_used"], 16)
        self.apply("settle", task_id="one", token=claim["token"], outcome="proposed",
                   evidence_ref="evidence/result", evidence_sha256="a" * 64,
                   quiescence_ref="evidence/owned-jobs-joined", unlaunched=False)
        self.assertEqual(self.summary()["capacity_used"], 15)
        self.apply("claim", worker_id=None, task_id="two")

    def test_stale_incomplete_future_and_unknown_observations_never_admit(self):
        self.put(task_spec("task"))
        self.reject("claim", worker_id=None, task_id="task")
        for changes in ({"complete": False}, {"observed_at": self.now + 1},
                        {"observed_at": self.now - 61}):
            with self.subTest(changes=changes):
                before = copy.deepcopy(self.state)
                with self.assertRaises(ValueError):
                    self.reconcile(**changes)
                self.assertEqual(self.state, before)
        self.reconcile([{"id": "unresolved", "state": "unknown"}])
        self.reject("claim", worker_id=None, task_id="task")
        self.reconcile([{"id": "unresolved", "state": "quiescent"}], resources_ready=False)
        self.reject("claim", worker_id=None, task_id="task")
        self.reconcile()
        self.now += 61
        self.assertFalse(self.summary()["admission_ready"])
        self.reject("claim", worker_id=None, task_id="task")

    def test_missing_external_worker_remains_unknown_until_explicit_quiescence(self):
        self.put(task_spec("task"))
        self.reconcile([{"id": "external", "state": "active"}])
        self.reconcile()
        self.assertEqual(self.summary()["capacity_used"], 1)
        self.assertFalse(self.summary()["admission_ready"])
        self.reject("claim", worker_id=None, task_id="task")
        self.reconcile([{"id": "external", "state": "quiescent"}])
        self.assertEqual(self.summary()["capacity_used"], 0)
        self.apply("claim", worker_id=None, task_id="task")

    def test_previous_quiescence_cannot_settle_a_reactivated_worker(self):
        self.put(task_spec("task"))
        self.reconcile([{"id": "worker", "state": "quiescent"}])
        self.now += 1
        claim = self.apply("claim", worker_id="worker", task_id="task")
        self.now += 1
        self.apply("bind", task_id="task", token=claim["token"], worker_id="worker")
        self.now += 1
        payload = {"task_id": "task", "token": claim["token"], "outcome": "proposed",
                   "evidence_ref": "evidence/result", "evidence_sha256": "a" * 64,
                   "quiescence_ref": "evidence/joined", "unlaunched": False}
        self.reject("settle", **payload)
        self.now += 1
        self.reconcile([{"id": "worker", "state": "quiescent"}])
        self.apply("settle", **payload)

    def test_resubmitting_prelaunch_quiescence_cannot_release_a_worker(self):
        self.put(task_spec("task"))
        self.reconcile([{"id": "worker", "state": "quiescent"}])
        old_observed_at = self.now
        self.now += 1
        claim = self.apply("claim", worker_id="worker", task_id="task")
        self.now += 1
        self.apply("bind", task_id="task", token=claim["token"], worker_id="worker")
        self.now += 1
        try:
            self.reconcile([{"id": "worker", "state": "quiescent"}], observed_at=old_observed_at)
        except ValueError:
            pass  # Rejecting the stale observation itself is also a safe boundary.
        self.reject("settle", task_id="task", token=claim["token"], outcome="proposed",
                    evidence_ref="evidence/result", evidence_sha256="a" * 64,
                    quiescence_ref="evidence/reused-observation", unlaunched=False)

    def test_prelaunch_empty_roster_cannot_prove_an_unlaunched_attempt(self):
        self.put(task_spec("task"))
        self.reconcile()
        self.now += 1
        claim = self.apply("claim", worker_id=None, task_id="task")
        self.now += 1
        payload = {"task_id": "task", "token": claim["token"], "outcome": "cancelled",
                   "evidence_ref": "evidence/no-launch", "evidence_sha256": "a" * 64,
                   "quiescence_ref": "evidence/complete-roster", "unlaunched": True}
        self.reject("settle", **payload)
        self.now += 1
        self.reconcile()
        self.apply("settle", **payload)

    def test_out_of_range_clock_is_a_bounded_validation_error(self):
        self.put(task_spec("task"))
        before = copy.deepcopy(self.state)
        with self.assertRaises(ValueError):
            self.reconcile(observed_at=10**400)
        self.assertEqual(self.state, before)

    def test_time_and_new_generation_do_not_release_unknown_launches(self):
        self.put(*(task_spec(f"task-{index}") for index in range(17)))
        self.reconcile()
        claims = [self.apply("claim", worker_id=None, task_id=f"task-{index}") for index in range(16)]
        self.now += 3600
        self.generation, self.epoch = "3" * 32, "4" * 32
        self.reject("claim", worker_id=None, task_id="task-16")
        self.reconcile()
        self.assertEqual(self.summary()["capacity_used"], 16)
        self.reject("claim", worker_id=None, task_id="task-16")
        self.apply("bind", task_id="task-0", token=claims[0]["token"], worker_id="late-worker")
        self.assertEqual(self.summary()["capacity_used"], 16)

    def test_settlement_needs_matching_attempt_and_affirmative_quiescence(self):
        self.put(task_spec("task"))
        self.reconcile()
        claim = self.apply("claim", worker_id=None, task_id="task")
        self.apply("bind", task_id="task", token=claim["token"], worker_id="worker")
        payload = {"task_id": "task", "token": claim["token"], "outcome": "proposed",
                   "evidence_ref": "evidence/result", "evidence_sha256": "a" * 64,
                   "quiescence_ref": "evidence/joined", "unlaunched": False}
        for workers in ([], [{"id": "worker", "state": "active"}],
                        [{"id": "worker", "state": "unknown"}]):
            self.reconcile(workers)
            self.reject("settle", **payload)
        self.reconcile([{"id": "worker", "state": "quiescent"}])
        self.reject("settle", **{**payload, "token": "0" * 32})
        self.apply("settle", **payload)
        self.assertEqual(self.state["tasks"]["task"]["state"], "proposed")

    def test_cancelled_unlaunched_attempt_requires_explicit_reconciliation(self):
        self.put(task_spec("task"))
        self.reconcile()
        claim = self.apply("claim", worker_id=None, task_id="task")
        payload = {"task_id": "task", "token": claim["token"], "outcome": "cancelled",
                   "evidence_ref": "evidence/no-launch", "evidence_sha256": "a" * 64,
                   "quiescence_ref": "evidence/complete-roster", "unlaunched": True}
        self.reconcile([{"id": "unknown", "state": "unknown"}])
        self.reject("settle", **payload)
        self.reconcile([{"id": "unknown", "state": "quiescent"}])
        self.apply("settle", **payload)
        self.assertEqual(self.summary()["capacity_used"], 0)
        self.apply("retry", task_id="task", reason_ref="evidence/retry-authorized")
        self.assertEqual(len(self.state["tasks"]["task"]["attempts"]), 1)

    def test_lost_response_replay_never_creates_a_second_dispatch(self):
        self.put(task_spec("task"))
        self.reconcile()
        revision = self.state["revision"]
        request = self.request("claim", worker_id=None, task_id="task")
        claim = self.apply_request(request)
        before = copy.deepcopy(self.state)
        replay = self.apply_request(request, expected=revision)
        self.assertEqual(self.state, before)
        self.assertEqual(replay["token"], claim["token"])
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["dispatch_allowed"])
        changed = {**request, "payload": {"task_id": "other"}}
        with self.assertRaises(ValueError):
            self.apply_request(changed, expected=revision)
        with self.assertRaises(ValueError):
            self.apply_request(request, expected=revision + 1)
        self.generation = "5" * 32
        replay = self.apply_request(request, expected=revision)
        self.assertFalse(replay["dispatch_allowed"])
        self.assertEqual(self.state, before)

    def test_reused_worker_handle_does_not_validate_an_old_attempt_token(self):
        self.put(task_spec("task"))
        self.reconcile()
        old = self.propose("task", worker_id="reused")
        self.apply("retry", task_id="task", reason_ref="evidence/fix-review-findings")
        current = self.apply("claim", worker_id="reused", task_id="task")
        self.assertNotEqual(old["token"], current["token"])
        self.apply("bind", task_id="task", token=current["token"], worker_id="reused")
        self.reject("settle", task_id="task", token=old["token"], outcome="proposed",
                    evidence_ref="evidence/old", evidence_sha256="a" * 64,
                    quiescence_ref="evidence/old-join", unlaunched=False)
        self.assertEqual(len(self.state["tasks"]["task"]["attempts"]), 2)

    def test_replan_stale_proposal_preserves_attempts_and_cumulative_limit(self):
        spec = task_spec("task", attempt_limit=2)
        self.put(spec)
        self.reconcile()
        self.propose("task")
        prior_attempts = copy.deepcopy(self.state["tasks"]["task"]["attempts"])
        new_base = "6" * 40
        self.reconcile(base_id=new_base)
        self.reject("accept", task_id="task", base_id=new_base,
                    evidence_ref="evidence/accepted", evidence_sha256="9" * 64)
        replan = {**spec, "base_id": new_base, "inputs_sha256": "7" * 64}
        self.reject("replan", task_id="task", reason_ref="evidence/rebase",
                    spec={**replan, "attempt_limit": None})
        self.apply("replan", task_id="task", reason_ref="evidence/rebase", spec=replan)
        record = self.state["tasks"]["task"]
        self.assertEqual(record["state"], "queued")
        self.assertEqual(record["attempts"], prior_attempts)
        self.assertIsNone(record["result"])
        self.apply("claim", worker_id=None, task_id="task")
        self.assertEqual(len(self.state["tasks"]["task"]["attempts"]), 2)

    def test_serial_acceptance_keeps_accepted_records_immutable(self):
        self.put(task_spec("accepted"))
        self.reconcile()
        self.propose("accepted")
        self.accept("accepted")
        before = copy.deepcopy(self.state["tasks"]["accepted"])
        self.reject("put", **put_payload([task_spec("accepted", inputs_sha256="0" * 64)]))
        self.reject("replan", task_id="accepted", reason_ref="evidence/rebase",
                    spec=task_spec("accepted", base_id="0" * 40))
        self.assertEqual(self.state["tasks"]["accepted"], before)

    def test_summary_is_read_only_and_never_exposes_attempt_tokens(self):
        self.put(task_spec("task"))
        self.reconcile()
        claim = self.apply("claim", worker_id=None, task_id="task")
        before = copy.deepcopy(self.state)
        summary = self.summary()
        serialized = json.dumps(summary, sort_keys=True)
        self.assertNotIn(claim["token"], serialized)
        self.assertNotIn("contract_sha256", serialized)
        self.assertEqual(self.state, before)

    def test_unknown_fields_oversized_inventory_and_foreign_identity_fail_closed(self):
        self.put(task_spec("kept"))
        self.reject("put", **{**put_payload([]), "unexpected": True})
        self.reject("put", **put_payload([task_spec(f"task-{index}") for index in range(queue.MAX_TASKS + 1)]))
        invalid = self.request("claim", worker_id=None, task_id="kept")
        invalid["unexpected"] = True
        with self.assertRaises(ValueError):
            self.apply_request(invalid)
        before = copy.deepcopy(self.state)
        self.identity = {**self.identity, "session_id": "foreign"}
        with self.assertRaises(ValueError):
            self.summary()
        self.assertEqual(self.state, before)

    def test_sealed_transfer_preserves_evidence_and_requires_new_roster(self):
        self.put(task_spec("accepted"), task_spec("next"))
        self.reconcile()
        self.propose("accepted")
        self.accept("accepted")
        self.apply("seal", handoff_ref="evidence/owner-transfer")
        sealed = copy.deepcopy(self.state)
        self.reject("claim", worker_id=None, task_id="next")
        self.identity = {**self.identity, "session_id": "successor"}
        self.state = None
        digest = hashlib.sha256(json.dumps(sealed, sort_keys=True, separators=(",", ":"),
                                          allow_nan=False).encode()).hexdigest()
        self.apply_request(self.request(
            "adopt", source_session="primary", source_revision=sealed["revision"],
            source_sha256=digest, ownership_ref="evidence/canonical-transfer",
        ), adopted={"state": sealed, "sha256": digest})
        self.assertEqual(self.state["tasks"], sealed["tasks"])
        self.assertFalse(self.summary()["admission_ready"])
        self.reject("claim", worker_id=None, task_id="next")
        self.reconcile()
        self.apply("claim", worker_id=None, task_id="next")

    def test_unresolved_queue_cannot_be_sealed_or_silently_replaced(self):
        self.put(task_spec("task"))
        self.reconcile()
        self.apply("claim", worker_id=None, task_id="task")
        self.reject("seal", handoff_ref="evidence/handoff")
        self.reject("put", **{**put_payload([]), "objective_sha256": "0" * 64})


class RetirementTests(QueueFixture):
    """Terminal lead disposition preserves task history and any original output."""

    def test_never_started_retirement_preserves_history_and_has_no_output(self):
        for kind in ("coding", "review"):
            for hold in (None, "missing-input"):
                with self.subTest(kind=kind, hold=hold):
                    self.setUp()
                    spec = task_spec("obsolete", kind=kind, hold=hold)
                    self.put(spec, task_spec("dependent", depends_on=["obsolete"]))
                    self.apply("replan", task_id="obsolete", reason_ref="evidence/input-review",
                               spec={**spec, "inputs_sha256": "6" * 64})
                    self.reconcile()
                    before = copy.deepcopy(self.state)
                    request = self.request("retire", **self.retire_payload())
                    result = self.apply_request(request)
                    retired = self.state["tasks"]["obsolete"]
                    self.assertEqual(retired["state"], "retired")
                    self.assertEqual(retired["result"], {"evidence_ref": "evidence/obsolete-contract",
                                                         "evidence_sha256": "7" * 64,
                                                         "output_sha256": None})
                    expected = copy.deepcopy(before)
                    expected["revision"] += 1
                    expected["tasks"]["obsolete"].update(state="retired", result=retired["result"])
                    expected["receipts"].append(self.state["receipts"][-1])
                    self.assertEqual(self.state, expected)
                    decoded = queue.storage_decoded(json.loads(queue.storage_encoded(self.state)))
                    queue.validate(decoded, self.identity)
                    self.assertEqual(decoded, self.state)
                    self.assertNotIn("dependent", self.summary()["ready_ids"])
                    self.assertEqual(self.summary()["capacity_used"], 0)
                    self.reject("claim", task_id="dependent", worker_id=None)
                    self.reject("claim", task_id="obsolete", worker_id=None)
                    self.reject("retry", task_id="obsolete", reason_ref="evidence/retry")
                    self.reject("replan", task_id="obsolete", reason_ref="evidence/replan", spec=retired["spec"])
                    snapshot = copy.deepcopy(self.state)
                    replay = self.apply_request(request, expected=before["revision"])
                    self.assertEqual(replay, {**result, "replayed": True, "dispatch_allowed": False})
                    self.assertEqual(self.state, snapshot)

    def retire_payload(self, task_id="obsolete"):
        return {"task_id": task_id, "evidence_ref": "evidence/obsolete-contract",
                "evidence_sha256": "7" * 64}

    def proposed(self, *, kind="coding", attempt_limit=1):
        spec = task_spec("obsolete", kind=kind, attempt_limit=attempt_limit)
        self.put(spec, task_spec("dependent", depends_on=["obsolete"]))
        # Existing replans, as well as attempts and receipts, are immutable history.
        self.apply("replan", task_id="obsolete", reason_ref="evidence/input-review",
                   spec={**spec, "inputs_sha256": "6" * 64})
        self.reconcile()
        if kind == "planning":
            self.assign_planners("obsolete")
        self.propose("obsolete")

    def test_retire_stale_exhausted_proposal_preserves_all_history(self):
        for kind in ("coding", "review"):
            with self.subTest(kind=kind):
                self.setUp()
                self.proposed(kind=kind)
                new_base = "5" * 40
                self.reconcile(base_id=new_base)
                self.reject("accept", task_id="obsolete", base_id=new_base,
                            evidence_ref="evidence/revalidation", evidence_sha256="9" * 64)
                # Requeueing cannot create another attempt within this exhausted budget.
                requeued, _ = queue.apply(
                    self.state, self.request("replan", task_id="obsolete", reason_ref="evidence/rebase",
                                             spec={**self.state["tasks"]["obsolete"]["spec"], "base_id": new_base}),
                    expected_revision=self.state["revision"], identity=self.identity,
                    epoch=self.epoch, generation=self.generation, now=self.now)
                view = queue.summary(requeued, identity=self.identity, epoch=self.epoch,
                                     generation=self.generation, now=self.now)
                obsolete = next(task for task in view["tasks"] if task["id"] == "obsolete")
                self.assertEqual(obsolete["readiness_reason"], "attempt_budget")
                before = copy.deepcopy(self.state)
                payload = self.retire_payload()
                result = self.apply("retire", **payload)
                retired = self.state["tasks"]["obsolete"]
                self.assertEqual(result, {"status": "retired", "revision": before["revision"] + 1,
                                          "task_id": "obsolete"})
                self.assertEqual(retired["state"], "retired")
                self.assertEqual(retired["result"], {"evidence_ref": payload["evidence_ref"],
                                                     "evidence_sha256": payload["evidence_sha256"],
                                                     "output_sha256": "a" * 64})
                expected = copy.deepcopy(before)
                expected["revision"] += 1
                expected["tasks"]["obsolete"]["state"] = "retired"
                expected["tasks"]["obsolete"]["result"] = retired["result"]
                expected["receipts"].append(self.state["receipts"][-1])
                self.assertEqual(queue.encoded(self.state), queue.encoded(expected))
                self.assertEqual(retired["attempts"][-1]["state"], "proposed")
                self.assertEqual(retired["attempts"][-1]["result"]["evidence_ref"], "evidence/result")
                self.assertEqual(self.summary()["state_counts"]["retired"], 1)
                self.assertEqual(self.summary()["capacity_used"], 0)
                self.reconcile()  # The dependency still cannot become ready at its own current base.
                self.assertNotIn("dependent", self.summary()["ready_ids"])
                self.reject("claim", task_id="dependent", worker_id=None)

    def test_retire_requires_active_current_owner_revision_and_fresh_complete_roster(self):
        self.proposed()
        self.assert_retirement_custody()

    def test_never_started_retirement_requires_the_same_current_custody(self):
        self.put(task_spec("obsolete", hold="input"))
        self.reconcile()
        self.assert_retirement_custody()

    def assert_retirement_custody(self):
        original = copy.deepcopy(self.state)
        request = self.request("retire", **self.retire_payload())
        binding = {"expected_revision": self.state["revision"], "identity": self.identity,
                   "epoch": self.epoch, "generation": self.generation, "now": self.now}
        for changes in ({"active": False}, {"expected_revision": self.state["revision"] - 1},
                        {"identity": {**self.identity, "session_id": "other"}},
                        {"epoch": "3" * 32}, {"generation": "4" * 32},
                        {"now": self.now + queue.FRESH_SECONDS + 1}, {"now": self.now - 1}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    queue.apply(self.state, request, **{**binding, **changes})
                self.assertEqual(self.state, original)
        for mode in ("missing", "incomplete"):
            invalid = copy.deepcopy(self.state)
            if mode == "missing":
                invalid["roster"] = None
            else:
                invalid["roster"]["complete"] = False
            before = copy.deepcopy(invalid)
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                queue.apply(invalid, request, **binding)
            self.assertEqual(invalid, before)

    def test_retire_rejects_malformed_evidence_and_payload_fields(self):
        self.proposed()
        good = self.retire_payload()
        for changes in ({"evidence_ref": "https://example.invalid/decision"},
                        {"evidence_ref": "evidence/../decision"}, {"evidence_ref": ""},
                        {"evidence_sha256": "x" * 64}, {"evidence_sha256": "7" * 63},
                        {"evidence_sha256": None}, {"unexpected": True}, {"task_id": "missing"}):
            with self.subTest(changes=changes):
                self.reject("retire", **{**good, **changes})
        for field in good:
            with self.subTest(missing=field):
                self.reject("retire", **{key: value for key, value in good.items() if key != field})

    def test_retire_rejects_every_ineligible_state_and_undelivered_assigned_planner(self):
        for state in ("queued", "reserved", "running", "unknown", "failed", "cancelled", "accepted", "retired"):
            with self.subTest(state=state):
                self.setUp()
                self.put(task_spec("obsolete"))
                self.reconcile()
                if state == "queued":
                    self.propose("obsolete")
                    self.apply("retry", task_id="obsolete", reason_ref="evidence/retry")
                elif state in {"accepted", "retired"}:
                    self.propose("obsolete")
                    if state == "accepted":
                        self.accept("obsolete")
                    else:
                        self.apply("retire", **self.retire_payload())
                elif state != "queued":
                    claim = self.apply("claim", task_id="obsolete", worker_id=None)
                    if state == "running":
                        self.apply("bind", task_id="obsolete", token=claim["token"], worker_id="worker")
                    elif state == "unknown":
                        self.generation = "4" * 32
                        self.reconcile()
                    elif state in {"failed", "cancelled"}:
                        self.reconcile()
                        self.apply("settle", task_id="obsolete", token=claim["token"], outcome=state,
                                   evidence_ref="evidence/failed", evidence_sha256="8" * 64,
                                   quiescence_ref="evidence/never-launched", unlaunched=True)
                self.assertEqual(self.state["tasks"]["obsolete"]["state"], state)
                self.reject("retire", **self.retire_payload())
        self.setUp()
        self.proposed(kind="planning")
        self.reject("retire", **self.retire_payload())

    def test_retired_task_cannot_relaunch_replan_retry_accept_or_resettle(self):
        self.proposed()
        self.apply("retire", **self.retire_payload())
        retired = copy.deepcopy(self.state["tasks"]["obsolete"])
        self.reject("claim", task_id="obsolete", worker_id=None)
        self.reject("retry", task_id="obsolete", reason_ref="evidence/retry")
        self.reject("replan", task_id="obsolete", reason_ref="evidence/replan", spec=retired["spec"])
        self.reject("accept", task_id="obsolete", base_id=BASE,
                    evidence_ref="evidence/accept", evidence_sha256="9" * 64)
        self.reject("settle", task_id="obsolete", token=retired["attempts"][-1]["id"], outcome="cancelled",
                    evidence_ref="evidence/cancel", evidence_sha256="8" * 64,
                    quiescence_ref="evidence/joined", unlaunched=False)
        self.put(retired["spec"])
        self.assertEqual(self.state["tasks"]["obsolete"], retired)

    def test_retirement_validation_binds_original_proposal_kind_and_digest(self):
        self.proposed()
        self.apply("retire", **self.retire_payload())
        for field, value in (("output_sha256", "9" * 64), ("output_sha256", None), ("evidence_sha256", "invalid"),
                             ("evidence_ref", "../decision"), ("base_id", BASE)):
            invalid = copy.deepcopy(self.state)
            invalid["tasks"]["obsolete"]["result"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                queue.validate(invalid, self.identity)
        for mode in ("invalid-kind", "failed", "missing"):
            invalid = copy.deepcopy(self.state)
            task = invalid["tasks"]["obsolete"]
            if mode == "invalid-kind":
                task["spec"]["kind"] = "unknown"
            elif mode == "missing":
                task["result"].pop("output_sha256")
            else:
                task["attempts"][-1]["state"] = "failed"
                task["attempts"][-1]["result"]["outcome"] = "failed"
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                queue.validate(invalid, self.identity)

    def test_planning_zero_attempt_retirement_keeps_assignment_and_custody_guards(self):
        for assigned in (False, True):
            with self.subTest(assigned=assigned):
                self.setUp()
                self.put(task_spec("obsolete", kind="planning", hold="input"))
                self.reconcile()
                if assigned:
                    self.assign_planners("obsolete")
                self.assert_retirement_custody()
                before = copy.deepcopy(self.state)
                self.apply("retire", **self.retire_payload())
                task = self.state["tasks"]["obsolete"]
                self.assertEqual(task["attempts"], [])
                self.assertIsNone(task["result"]["output_sha256"])
                self.assertEqual(task["spec"], before["tasks"]["obsolete"]["spec"])
                self.assertEqual(self.state["receipts"][:-1], before["receipts"])
                self.assertEqual(queue._active_planning_areas(self.state), set())
                queue.validate(queue.storage_decoded(json.loads(queue.storage_encoded(self.state))), self.identity)

    def test_retirement_exact_replay_is_read_only_even_inactive_and_sealed(self):
        self.proposed()
        request = self.request("retire", **self.retire_payload())
        revision = self.state["revision"]
        original = self.apply_request(request)
        self.apply("seal", handoff_ref="evidence/handoff")
        before = copy.deepcopy(self.state)
        replayed, receipt = queue.apply(self.state, request, expected_revision=revision,
                                       identity=self.identity, epoch="3" * 32, generation="4" * 32,
                                       now=self.now + 100, active=False)
        self.assertEqual(replayed, before)
        self.assertEqual(self.state, before)
        self.assertEqual(receipt, {**original, "replayed": True, "dispatch_allowed": False})
        changed = copy.deepcopy(request)
        changed["payload"]["evidence_sha256"] = "8" * 64
        for replay, expected in ((changed, revision), (request, revision + 1)):
            with self.assertRaises(ValueError):
                self.apply_request(replay, expected=expected)
            self.assertEqual(self.state, before)

    def test_sealed_adoption_preserves_retirement_without_reviving_credit(self):
        self.proposed()
        self.assert_retirement_adoption()

    def test_never_started_retirement_adoption_preserves_null_output_and_empty_attempts(self):
        self.put(task_spec("obsolete", hold="input"), task_spec("dependent", depends_on=["obsolete"]))
        self.reconcile()
        self.assert_retirement_adoption()
        self.assertEqual(self.state["tasks"]["obsolete"]["attempts"], [])
        self.assertIsNone(self.state["tasks"]["obsolete"]["result"]["output_sha256"])

    def assert_retirement_adoption(self):
        self.apply("retire", **self.retire_payload())
        self.apply("seal", handoff_ref="evidence/handoff")
        sealed = copy.deepcopy(self.state)
        self.identity = {**self.identity, "session_id": "successor"}
        self.state = None
        source_digest = queue.digest(sealed)
        self.apply_request(self.request("adopt", source_session="primary", source_revision=sealed["revision"],
                                        source_sha256=source_digest, ownership_ref="evidence/transfer"),
                           adopted={"state": sealed, "sha256": source_digest})
        self.assertEqual(self.state["tasks"], sealed["tasks"])
        self.assertEqual(self.state["receipts"][:-1], sealed["receipts"])
        self.reconcile()
        self.assertEqual(self.summary()["ready_ids"], [])
        self.reject("retry", task_id="obsolete", reason_ref="evidence/retry")
        self.reject("replan", task_id="obsolete", reason_ref="evidence/replan",
                    spec=self.state["tasks"]["obsolete"]["spec"])
        self.reject("claim", task_id="dependent", worker_id=None)

    def test_never_started_retirement_validation_rejects_fabricated_output(self):
        self.put(task_spec("obsolete"))
        self.reconcile()
        self.apply("retire", **self.retire_payload())
        for mode in ("output", "missing-output", "invalid-kind"):
            invalid = copy.deepcopy(self.state)
            task = invalid["tasks"]["obsolete"]
            if mode == "output":
                task["result"]["output_sha256"] = "a" * 64
            elif mode == "missing-output":
                task["result"].pop("output_sha256")
            else:
                task["spec"]["kind"] = "unknown"
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                queue.validate(invalid, self.identity)

    def test_retirement_uses_cleanup_reserve_but_never_exceeds_hard_storage_bounds(self):
        self.proposed()
        before = copy.deepcopy(self.state)
        with patch.object(queue, "MAX_RECEIPTS", len(before["receipts"])):
            self.reject("retire", **self.retire_payload())
        with patch.object(queue, "MAX_BYTES", len(queue.encoded(before))):
            self.reject("retire", **self.retire_payload())
        with patch.object(queue, "MAX_RECEIPTS", len(before["receipts"]) + queue.CLEANUP_RECEIPTS):
            self.reject("put", **put_payload([]))
            self.apply("retire", **self.retire_payload())


class PoolPolicyTests(QueueFixture):
    """Pool charges and native handles are independent, atomic admission limits."""

    def test_planning_four_and_implementation_sixteen_are_independent_caps(self):
        self.put(*(task_spec(f"plan-{i}", kind="planning") for i in range(5)),
                 *(task_spec(f"code-{i:02d}") for i in range(16)),
                 task_spec("review", kind="review"))
        self.reconcile()
        self.assign_planners(*(f"plan-{i}" for i in range(5)))
        for i in range(4):
            self.apply("claim", task_id=f"plan-{i}", worker_id=None)
        self.reject("claim", task_id="plan-4", worker_id=None)
        for i in range(15):
            self.apply("claim", task_id=f"code-{i:02d}", worker_id=None)
        self.apply("claim", task_id="review", worker_id=None)
        view = self.summary()
        self.assertEqual(view["worker_limit"], 20)
        self.assertEqual(view["capacity_used"], 20)
        self.assertEqual(view["pools"]["planning"]["charged"], 4)
        self.assertEqual(view["pools"]["planning"]["limit"], 4)
        self.assertEqual(view["pools"]["implementation"]["charged"], 16)
        self.assertEqual(view["pools"]["implementation"]["limit"], 16)
        self.assertEqual(view["lead_count"], 1)
        self.assertEqual(view["total_limit"], 21)
        self.assertEqual(view["total_charged"], 21)
        self.assertEqual(view["native_capacity"]["charged"], 21)
        self.reject("claim", task_id="code-15", worker_id=None)
        self.reject("claim", task_id="plan-4", worker_id=None)

    def test_full_implementation_pool_leaves_planning_headroom(self):
        self.put(*(task_spec(f"review-{i:02d}", kind="review") for i in range(17)),
                 task_spec("plan", kind="planning"))
        self.reconcile()
        for i in range(16):
            self.apply("claim", task_id=f"review-{i:02d}", worker_id=None)
        self.assign_planners("plan")
        view = self.summary()
        self.assertEqual(view["dispatchable_all_ids"], ["plan"])
        self.assertEqual(view["dispatchable_ids"], [])
        self.assertEqual(view["dispatchable_by_pool"], {"planning": ["plan"], "implementation": []})
        self.reject("claim", task_id="review-16", worker_id=None)
        self.apply("claim", task_id="plan", worker_id=None)

    def test_task_kind_cannot_be_rewritten_to_bypass_a_full_pool(self):
        original = task_spec("plan", kind="planning")
        self.put(original)
        self.reconcile()
        self.assign_planners("plan")
        self.reject("put", **put_payload([{**original, "kind": "coding"}]))
        self.reject("replan", task_id="plan", reason_ref="evidence/relabel",
                    spec={**original, "kind": "coding"})
        self.apply("claim", task_id="plan", worker_id=None)
        self.assertEqual(self.summary()["pools"]["planning"]["charged"], 1)
        self.assertEqual(self.summary()["pools"]["implementation"]["charged"], 0)

    def test_shared_priority_batch_cannot_spend_one_native_slot_in_both_pools(self):
        self.put(task_spec("plan", kind="planning", priority=90),
                 task_spec("code", priority=80), task_spec("review", kind="review", priority=70))
        self.reconcile(limit_total=2)
        self.assign_planners("plan")
        view = self.summary()
        self.assertEqual(view["ready_ids"], ["code"])
        self.assertEqual(view["shortfall"], 9)
        self.assertEqual(view["dispatchable_all_ids"], ["plan"])
        self.assertEqual(view["dispatchable_ids"], [])
        self.assertEqual(view["counts"]["dispatchable_total"], 1)
        self.assertEqual(view["counts"]["dispatchable_planning"], 1)
        self.assertEqual(view["counts"]["dispatchable_implementation"], 0)
        self.assertEqual(view["dispatchable_targets"], [{"task_id": "plan", "worker_id": None}])
        self.assertEqual(view["dispatchable_by_pool"], {"planning": ["plan"], "implementation": []})
        details = {row["id"]: row for row in view["tasks"]}
        self.assertTrue(details["plan"]["dispatchable"])
        self.assertEqual(details["plan"]["pool"], "planning")
        self.assertFalse(details["code"]["dispatchable"])
        self.assertEqual(details["code"]["launch_reason"], "batch_native_capacity")
        self.assertEqual(details["review"]["pool"], "implementation")

    def test_batch_simulates_both_pool_limits_and_remains_read_only(self):
        self.put(*(task_spec(f"a-plan-{i}", kind="planning") for i in range(5)),
                 *(task_spec(f"b-code-{i:02d}") for i in range(17)))
        self.reconcile()
        self.assign_planners(*(f"a-plan-{i}" for i in range(5)))
        before = copy.deepcopy(self.state)
        view = self.summary()
        selected = [f"a-plan-{i}" for i in range(4)] + [f"b-code-{i:02d}" for i in range(16)]
        self.assertEqual(view["dispatchable_all_ids"], selected)
        self.assertEqual(view["dispatchable_ids"], selected[4:])
        self.assertEqual(view["counts"]["dispatchable_total"], 20)
        self.assertEqual(view["counts"]["ready_coding"], 17)
        self.assertEqual(view["dispatchable_by_pool"]["planning"], selected[:4])
        self.assertEqual(view["dispatchable_by_pool"]["implementation"], selected[4:])
        self.assertFalse(view["dispatchable_all_ids_truncated"])
        self.assertFalse(view["dispatchable_targets_truncated"])
        self.assertEqual(self.state, before)

    def test_missing_unknown_and_replaced_native_observations_deny_new_claims(self):
        self.put(task_spec("code"))
        self.reconcile(native=False)
        self.assertEqual(self.summary()["counts"]["ready_coding"], 1)
        self.assertEqual(self.summary()["dispatchable_ids"], [])
        self.reject("claim", task_id="code", worker_id=None)
        self.observe_native(limit_total=2)
        self.assertEqual(self.summary()["dispatchable_ids"], ["code"])
        self.observe_native(complete=False, limit_total=None, lead_id=None, open_ids=None)
        self.assertFalse(self.summary()["admission_ready"])
        self.assertIsNone(self.summary()["native_capacity"]["limit_total"])
        self.reject("claim", task_id="code", worker_id=None)
        self.observe_native(limit_total=2)
        self.reconcile(native=False)
        self.assertEqual(self.summary()["dispatchable_ids"], [])
        self.reject("claim", task_id="code", worker_id=None)

    def test_native_observation_is_closed_bounded_and_roster_bound(self):
        self.put(task_spec("code"))
        self.reconcile()
        original = {
            "roster_observation_id": self.state["roster"]["observation_id"],
            "observed_at": self.now, "complete": True, "limit_total": 21,
            "lead_id": "lead", "open_ids": ["lead"],
            "evidence_ref": "evidence/native", "evidence_sha256": "a" * 64,
        }
        for change in (
            {"limit_total": True}, {"limit_total": 0}, {"limit_total": 258},
            {"limit_total": 2.0}, {"open_ids": ["lead", "lead"]},
            {"open_ids": ["other"]}, {"open_ids": "lead"},
            {"open_ids": ["lead", *[f"id-{i}" for i in range(257)]]},
            {"complete": False}, {"complete": 1}, {"evidence_sha256": "x" * 64},
            {"roster_observation_id": "0" * 32}, {"observed_at": self.now + 1},
            {"observed_at": 10**400}, {"extra": True},
        ):
            with self.subTest(change=change):
                self.reject("observe-native-capacity", **{**original, **change})
        # Lowering the ceiling below occupancy is evidence, not a rejected update.
        self.observe_native(limit_total=1, open_ids=["lead", "idle"])
        self.assertTrue(self.summary()["native_capacity"]["overcommitted"])
        self.reject("claim", task_id="code", worker_id=None)

    def test_native_observations_cannot_regress_or_survive_a_new_context(self):
        self.put(task_spec("code"))
        self.reconcile()
        prior = self.now
        self.now += 1
        self.observe_native()
        before = copy.deepcopy(self.state)
        with self.assertRaises(ValueError):
            self.observe_native(observed_at=prior)
        self.assertEqual(self.state, before)
        self.now += 61
        view = self.summary()
        self.assertIsNone(view["pools"]["planning"]["active"])
        self.assertIsNone(view["pools"]["implementation"]["active"])
        self.assertIsNone(view["native_capacity"]["open_count"])
        self.assertIsNone(view["total_active"])
        self.reject("claim", task_id="code", worker_id=None)
        self.generation = "3" * 32
        self.reconcile(native=False)
        self.reject("claim", task_id="code", worker_id=None)
        self.observe_native()
        self.apply("claim", task_id="code", worker_id=None)

    def test_open_idle_handles_consume_native_slots_without_pool_reservations(self):
        self.put(task_spec("code"), task_spec("plan", kind="planning"))
        self.reconcile(limit_total=2, open_ids=["lead", "unmanaged-idle"])
        view = self.summary()
        self.assertEqual(view["capacity_used"], 0)
        self.assertEqual(view["native_capacity"]["open_count"], 2)
        self.assertEqual(view["native_capacity"]["charged"], 2)
        self.assertEqual(view["native_capacity"]["reusable_handles"], 0)
        self.assertEqual(view["dispatchable_all_ids"], [])
        for kind in ("code", "plan"):
            self.reject("claim", task_id=kind, worker_id=None)
            self.reject("claim", task_id=kind, worker_id="unmanaged-idle")

    def test_bound_worker_missing_from_first_roster_holds_new_claims(self):
        self.put(task_spec("busy"), task_spec("independent"))
        self.reconcile()
        claim = self.apply("claim", task_id="busy", worker_id=None)
        self.apply("bind", task_id="busy", token=claim["token"], worker_id="new-worker")
        self.reconcile([])
        view = self.summary()
        self.assertEqual(self.state["tasks"]["busy"]["state"], "unknown")
        self.assertIsNone(view["total_active"])
        self.assertIsNone(view["pools"]["implementation"]["active"])
        self.assertEqual(view["total_charged"], 2)
        self.assertEqual(view["native_capacity"]["open_count"], 1)
        self.assertEqual(view["native_capacity"]["charged"], 2)
        self.assertFalse(view["dispatchable_all_ids"])
        self.reject("claim", task_id="independent", worker_id=None)

        self.reconcile([{"id": "new-worker", "state": "quiescent"}])
        self.apply("settle", task_id="busy", token=claim["token"], outcome="failed",
                   evidence_ref="evidence/failed", evidence_sha256="a" * 64,
                   quiescence_ref="evidence/returned", unlaunched=False)
        self.apply("retry", task_id="busy", reason_ref="evidence/retry")
        self.assertEqual(self.summary()["total_charged"], 1)
        self.assertEqual([a["id"] for a in self.state["tasks"]["busy"]["attempts"]], [claim["token"]])
        self.assertIn("busy", self.summary()["dispatchable_all_ids"])

    def test_fresh_unknown_worker_does_not_become_a_known_inactive_worker_in_totals(self):
        self.put(task_spec("code"))
        self.reconcile([{"id": "uncertain", "state": "unknown"}])
        view = self.summary()
        self.assertIsNone(view["pools"]["planning"]["active"])
        self.assertIsNone(view["pools"]["implementation"]["active"])
        self.assertIsNone(view["total_active"])
        self.assertEqual(view["total_charged"], 2)
        self.assertEqual(view["native_capacity"]["charged"], 2)
        self.assertEqual(view["counts"]["ready_coding"], 1)
        self.assertEqual(view["dispatchable_all_ids"], [])
        self.reject("claim", task_id="code", worker_id=None)

    def test_named_reuse_is_exclusive_and_binding_must_match_the_reserved_target(self):
        self.put(task_spec("finished"), task_spec("next"), task_spec("other", kind="planning"))
        self.reconcile()
        self.propose("finished", worker_id="reusable")
        self.observe_native(limit_total=2)
        prior = copy.deepcopy(self.state["tasks"]["finished"])
        self.reject("claim", task_id="next", worker_id=None)
        claim = self.apply("claim", task_id="next", worker_id="reusable")
        self.assign_planners("other")
        self.assertEqual(claim["target_worker_id"], "reusable")
        self.assertIsNone(self.state["tasks"]["next"]["attempts"][-1]["worker_id"])
        self.assertEqual(self.summary()["native_capacity"]["charged"], 2)
        self.reject("claim", task_id="other", worker_id="reusable")
        self.reject("bind", task_id="next", token=claim["token"], worker_id="wrong")
        self.apply("bind", task_id="next", token=claim["token"], worker_id="reusable")
        self.assertEqual(self.state["tasks"]["finished"], prior)
        self.assertEqual(self.summary()["capacity_used"], 1)

    def test_spawn_cannot_bind_an_existing_handle_even_after_a_new_inventory(self):
        self.put(task_spec("task"))
        self.reconcile([{"id": "reusable", "state": "quiescent"}])
        claim = self.apply("claim", task_id="task", worker_id=None)
        self.reject("bind", task_id="task", token=claim["token"], worker_id="reusable")
        self.reconcile()
        self.reject("bind", task_id="task", token=claim["token"], worker_id="reusable")
        self.apply("bind", task_id="task", token=claim["token"], worker_id="new-handle")

    def test_fresh_quiescent_managed_roster_handle_is_reusable_without_task_history(self):
        self.put(task_spec("task"))
        self.reconcile([{"id": "managed-idle", "state": "quiescent"}], limit_total=2)
        claim = self.apply("claim", task_id="task", worker_id="managed-idle")
        self.assertEqual(claim["target_worker_id"], "managed-idle")
        self.assertEqual(self.summary()["native_capacity"]["charged"], 2)

    def test_one_reusable_handle_is_not_allocated_to_both_pool_projections(self):
        self.put(task_spec("finished"), task_spec("plan", kind="planning", priority=90),
                 task_spec("code", priority=80))
        self.reconcile()
        self.propose("finished", worker_id="reusable")
        self.observe_native(limit_total=2)
        self.assign_planners("plan")
        view = self.summary()
        self.assertEqual(view["dispatchable_all_ids"], ["plan"])
        self.assertEqual(view["dispatchable_ids"], [])
        self.assertEqual(view["dispatchable_targets"], [{"task_id": "plan", "worker_id": "reusable"}])
        self.assertEqual(view["native_capacity"]["reusable_handles"], 1)
        detail = next(row for row in view["tasks"] if row["id"] == "plan")
        self.assertEqual(detail["target_worker_id"], "reusable")

    def test_lower_ceiling_and_resource_holds_also_deny_reuse(self):
        self.put(task_spec("finished"), task_spec("code"))
        self.reconcile()
        self.propose("finished", worker_id="reusable")
        self.observe_native(limit_total=1)
        self.assertTrue(self.summary()["native_capacity"]["overcommitted"])
        self.reject("claim", task_id="code", worker_id="reusable")
        self.reconcile([{"id": "reusable", "state": "quiescent"}], resources_ready=False)
        self.reject("claim", task_id="code", worker_id="reusable")
        self.reconcile([{"id": "reusable", "state": "quiescent"}], limit_total=2)
        self.apply("claim", task_id="code", worker_id="reusable")

    def test_known_active_bound_handles_are_not_double_charged_or_reusable(self):
        self.put(task_spec("working"), task_spec("waiting", kind="planning"))
        self.reconcile(limit_total=2)
        claim = self.apply("claim", task_id="working", worker_id=None)
        self.apply("bind", task_id="working", token=claim["token"], worker_id="worker")
        self.reconcile([{"id": "worker", "state": "active"}], limit_total=2)
        self.assign_planners("waiting")
        view = self.summary()
        self.assertEqual(view["pools"]["implementation"]["active"], 1)
        self.assertEqual(view["pools"]["implementation"]["charged"], 1)
        self.assertEqual(view["total_active"], 2)
        self.assertEqual(view["native_capacity"]["charged"], 2)
        self.reject("claim", task_id="waiting", worker_id="worker")
        self.reject("claim", task_id="waiting", worker_id=None)
        self.reconcile([], limit_total=2, open_ids=["lead"])
        self.assertEqual(self.summary()["native_capacity"]["charged"], 2)
        self.assertEqual(self.summary()["capacity_used"], 1)
        self.reject("claim", task_id="waiting", worker_id=None)

    def test_serial_obligations_exclude_work_across_pool_boundaries(self):
        for serial_kind, other_kind in (("planning", "coding"), ("review", "planning")):
            for first, second in (("serial", "other"), ("other", "serial")):
                with self.subTest(serial_kind=serial_kind, first=first):
                    self.setUp()
                    self.put(task_spec("serial", kind=serial_kind, write_keys=["dispatch:serial"]),
                             task_spec("other", kind=other_kind))
                    self.reconcile()
                    planner = "serial" if serial_kind == "planning" else "other"
                    if first == planner:
                        self.assign_planners(planner)
                    self.apply("claim", task_id=first, worker_id=None)
                    if first != planner:
                        self.assign_planners(planner)
                    self.reject("claim", task_id=second, worker_id=None)
                    self.assertEqual(self.summary()["dispatchable_all_ids"], [])

    def test_no_new_legacy_claim_shape_or_extra_pool_override_is_accepted(self):
        self.put(task_spec("task"))
        self.reconcile()
        for payload in ({"task_id": "task"}, {"task_id": "task", "worker_id": None, "pool": "planning"},
                        {"task_id": "task", "worker_id": False}, {"task_id": "task", "worker_id": "missing"}):
            with self.subTest(payload=payload):
                self.reject("claim", **payload)
        self.apply("claim", task_id="task", worker_id=None)

    def test_receipt_pressure_preserves_history_and_cleanup_headroom(self):
        self.put(task_spec("one"), task_spec("two"))
        self.reconcile()
        self.assertEqual(queue.MAX_RECEIPTS, 8192)
        self.assertEqual(queue.MAX_BYTES, 4 * 1024 * 1024)
        # A reduced test ceiling reaches the unchanged 64-receipt cleanup reserve
        # without generating a thousand unrelated operations.
        with patch.object(queue, "MAX_RECEIPTS", len(self.state["receipts"]) + 65):
            claim = self.apply("claim", task_id="one", worker_id=None)
            before = copy.deepcopy(self.state)
            self.reject("claim", task_id="two", worker_id=None)
            self.reconcile(native=False)
            self.apply("settle", task_id="one", token=claim["token"], outcome="cancelled",
                       evidence_ref="evidence/no-launch", evidence_sha256="a" * 64,
                       quiescence_ref="evidence/joined", unlaunched=True)
            self.assertEqual(self.state["receipts"][:len(before["receipts"])], before["receipts"])
            self.assertEqual(len(self.state["tasks"]["one"]["attempts"]), 1)
            self.assertEqual(self.state["tasks"]["one"]["state"], "cancelled")

    def test_byte_pressure_keeps_ready_work_but_never_advertises_a_launch(self):
        self.put(task_spec("one"))
        self.reconcile()
        before = copy.deepcopy(self.state)
        with patch.object(queue, "MAX_BYTES", len(queue.encoded(self.state)) + 32768 + 1):
            self.reject("claim", task_id="one", worker_id=None)
            view = self.summary()
            self.assertEqual(view["counts"]["ready_coding"], 1)
            self.assertEqual(view["counts"]["dispatchable_coding"], 0)
            self.assertFalse(view["admission_ready"])
            self.assertEqual(view["tasks"][0]["launch_reason"], "queue_storage_headroom")
        self.assertEqual(self.state, before)

    def test_one_storage_batch_is_shared_across_both_pools(self):
        self.put(task_spec("plan", kind="planning", priority=90), task_spec("code", priority=80))
        self.reconcile()
        self.assign_planners("plan")
        limit = len(queue.encoded(self.state)) + queue.CLEANUP_BYTES + queue.CLAIM_BYTES
        with patch.object(queue, "MAX_BYTES", limit):
            view = self.summary()
            self.assertEqual(view["storage"]["claim_slots"], 1)
            self.assertEqual(view["dispatchable_all_ids"], ["plan"])
            self.assertEqual(view["counts"]["ready_coding"], 1)
            self.assertEqual(view["tasks"][1]["launch_reason"], "batch_storage_headroom")
            claim = self.apply("claim", task_id="plan", worker_id=None)
            before = copy.deepcopy(self.state)
            self.reject("claim", task_id="code", worker_id=None)
            self.reconcile(native=False)
            self.apply("settle", task_id="plan", token=claim["token"], outcome="cancelled",
                       evidence_ref="evidence/not-launched", evidence_sha256="a" * 64,
                       quiescence_ref="evidence/quiescent", unlaunched=True)
            self.assertEqual(self.state["receipts"][:len(before["receipts"])], before["receipts"])

    def test_receipt_pressure_has_the_same_honest_launch_projection(self):
        self.put(task_spec("one"), task_spec("two"))
        self.reconcile()
        limit = len(self.state["receipts"]) + queue.CLEANUP_RECEIPTS
        with patch.object(queue, "MAX_RECEIPTS", limit):
            view = self.summary()
            self.assertEqual(view["storage"]["claim_slots"], 0)
            self.assertEqual(view["counts"]["ready_coding"], 2)
            self.assertEqual(view["dispatchable_all_ids"], [])
            self.assertFalse(view["admission_ready"])
            self.reject("claim", task_id="one", worker_id=None)

    def test_bounded_larger_state_keeps_history_and_original_resource_gates(self):
        tasks = [task_spec(f"task-{i:03d}", read_keys=[f"contract:{j:02d}/" + "a" * 170 for j in range(10)])
                 for i in range(300)]
        self.put(*tasks)
        self.reconcile(resources_ready=False)
        self.assertGreater(len(queue.encoded(self.state)), 512 * 1024)
        self.assertLess(len(queue.encoded(self.state)), queue.MAX_BYTES)
        before = copy.deepcopy(self.state)
        self.reject("claim", task_id="task-000", worker_id=None)
        self.reconcile()
        claim = self.apply("claim", task_id="task-000", worker_id=None)
        self.assertEqual(self.state["receipts"][:len(before["receipts"])], before["receipts"])
        self.assertEqual(len(self.state["tasks"]), 300)
        self.assertEqual(self.state["tasks"]["task-000"]["attempts"][0]["id"], claim["token"])

    def test_claim_allowance_covers_full_dependency_and_native_target_width(self):
        dependencies = [f"dependency-{i:02d}-".ljust(80, "x") for i in range(64)]
        consumer = "consumer-".ljust(80, "y")
        self.put(*(task_spec(name) for name in dependencies), task_spec(consumer, depends_on=dependencies))
        self.reconcile()
        for index, name in enumerate(dependencies):
            self.propose(name, worker_id=f"original-worker-{index}")
            self.accept(name)
        target = "worker-".ljust(160, "z")
        self.reconcile([{"id": target, "state": "quiescent"}])
        before = len(queue.encoded(self.state))
        self.apply("claim", task_id=consumer, worker_id=target)
        self.assertLess(len(queue.encoded(self.state)) - before, queue.CLAIM_BYTES)

    def test_exact_legacy_receipt_replays_before_new_payload_validation_without_migration(self):
        self.put(task_spec("old"), task_spec("next"))
        self.reconcile()
        request = self.request("claim", task_id="old", worker_id=None)
        prior_revision = self.state["revision"]
        claim = self.apply_request(request)
        # Reconstruct only the pinned v25 receipt wire shape; no old implementation
        # is executed and no compatibility branch is used for a new operation.
        legacy_request = copy.deepcopy(request)
        del legacy_request["payload"]["worker_id"]
        receipt = self.state["receipts"][-1]
        receipt["digest"] = hashlib.sha256(json.dumps(
            legacy_request, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode()).hexdigest()
        del receipt["result"]["target_worker_id"]
        before = copy.deepcopy(self.state)
        replay = self.apply_request(legacy_request, expected=prior_revision)
        self.assertEqual(self.state, before)
        self.assertEqual(replay["token"], claim["token"])
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["dispatch_allowed"])
        self.assertNotIn("target_worker_id", replay)
        self.assertEqual(self.summary()["native_capacity"]["charged"], 2)
        self.assertEqual(self.summary()["pools"]["implementation"]["charged"], 1)
        self.reject("claim", task_id="next")
        for changed in ({**legacy_request, "request_id": self.opaque()},
                        {**legacy_request, "payload": {"task_id": "next"}}):
            with self.assertRaises(ValueError):
                self.apply_request(changed, expected=prior_revision)
        self.generation, self.epoch = "3" * 32, "4" * 32
        self.now += 3600
        replay = self.apply_request(legacy_request, expected=prior_revision)
        self.assertFalse(replay["dispatch_allowed"])
        self.assertEqual(self.state, before)
        self.reconcile()
        self.assertEqual(self.state["tasks"]["old"]["state"], "unknown")
        self.assertEqual(self.summary()["native_capacity"]["charged"], 2)
        self.assertEqual(self.state["receipts"][:len(before["receipts"])], before["receipts"])


if __name__ == "__main__":
    unittest.main()
