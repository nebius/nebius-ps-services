#!/usr/bin/env python3
"""Useful queue transitions with simulated workers; native qualification is separate."""
import base64
import importlib.util
import json
import unittest
import zlib
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

_fixture_spec = importlib.util.spec_from_file_location("orchestration_fixture", Path(__file__).with_name("test_ready_queue.py"))
_fixture = importlib.util.module_from_spec(_fixture_spec)
_fixture_spec.loader.exec_module(_fixture)
QueueFixture, task_spec, queue = _fixture.QueueFixture, _fixture.task_spec, _fixture.queue

# Exact historical unassigned accepted state, captured through the original
# queue owner (source SHA256 a0961343523a790e906c501259762010ff4f61caf7fadbaf9772d75027182ebc).
# This literal restores test data only; it never invokes or relaxes current admission.
_HISTORICAL_UNASSIGNED = (
    "eJztWNty4zYM/Rf1NW14v+RXOjsekAQTNYqkleTsZnb87wUtO5ZjpxvH3YfOlC+xGV6Ag4MD0D+qtvtW"
    "3XHG2B9M3FT9UHdDdeduqgG/rnGcqrsfVdfjAFPdtdVdBTFiP1W0El6aDlL5f4ARVzV9rMIHB+3H5zph"
    "G3E1YKad+6+38wWYlkvGBxDa0Cp/5aBDJxgfZ2P7BtoWh2rz6uw8z/5xWFY2jGUDmUbQcYJtnGDCAkXs"
    "2gm/TyuaGIoTdwQrOdJ38YFO5j8ZZN49tgewxU8GrS8ITfX0Ui4fuo7iVd3m+vu0HvD2Wzc8jj2QlcXg"
    "caRDd54P9RMML8WRpm4R7sn2dt00N1UX/sI41c8LzOOVo3CFkD4cmK4cVYlXxLqfxuruzx9Vqu+3RK1S"
    "EEZ77nXwwWF2LGDGGLxiTgVtGMggUDiRILgUlLBBZxaFgcCMCIkVyn3vyX9MxMrnetxGge2y4njqAsYY"
    "vbV4XDfbbDocw2firMeSV33f1ESYzeZm4ZGwABJDlDlGwa0yUXumlZVgowTnyLeoBIBJisUAKsSQyP3k"
    "BNeePDzvET/1iF/mkT3yqAsjDs9b0n5ot9nu3l8tFihQXLs21s0JENaiRYEGpE9JCJWlz0JzmYQGYBCM"
    "zUoZIZwHWmkpvtEhYeCZAkxKngdCnAIhLgPCHQHRwjZ1IlDS7XIydk99g0UcpmGNF0nBewo53/J73T5T"
    "6neUxueU0l05PiFFDUKaQSufykT9VE+rqZugIWD5zY4oFAKY9jWnzPZYeFOSed75hTDtxgmH1eXM2iyp"
    "JRfUehOb1d6WN0STTjNgGWzgypiUTDaOM8mlM5n5mIPlOVPGYSg5ZgX4kDQkjcQ2JOadJ5o8JZq8jGj+"
    "iGgwTfjUf2wn0M5UUx2Y4sMKmqb7VurSzMaDOeooC3fQlGo53OO0KpWEwlGum+vEaRWlue4R24/Y80bj"
    "ssgMMtNgGNPShMBBKON9Vig5REbanX1gOQfvuRBSSosJcuRMhOz1ecTVKeLqMsTDO6qtl0it27Zu78+3"
    "FUdekm+OuIVMYCJG+RxBkQvS5qgCokYJUpKeuCQdwWC40Vk6JY2MHLTK573Up17qy7xMVyl5PFJy8xEl"
    "d95kjylRqZLMKsY5QshUsVL2yYqsJSUTx+iZNcpm7qxWSmurI8okgz8PhDkFwlwGBP6v5NcpuTij5DfV"
    "rBy/wxWiHo9F3V4u6sxa7ZEnCdGQgkcjvdPR6lQ6Rpe1yIEFY0hNDM9GRxUhUtLF6Bw3yN9pDO0p5+xl"
    "nMvvSIxbuNgPXd+NOzH+icZQ+2uk9kYB95KaXAfoBHBLnaGKxkrrAjVPJruconaRR4Y0K0h2bHQRzrvp"
    "Tt10l76Yzrvpl/3v4dl3zs0vN8f7Zip9+vF5RS5fmkufkdTz2UUQdush4kiRgPSyt33OsPkptL3gNeVe"
    "36XV13WNYySRqTZftq9XKMK8qOVjgXIP96HBmE/9HMQN1E9vW72EpBBF315Wfd2WSze/+HX8sf6obvv1"
    "NB40N185SgyHVLdFLsntPfwk67npuhnhvCXwKzS/DIXNMvneq0S7FefqD1w5ChbriTIOj9VsAcobY/7q"
    "6na7ZN02sG7jQ+FqhmbEwl0SqINx6Flw0tBzUGcnJaJPkbSMZc2E1ZwZHnVSJHop5KCs0oEpwTPPUQvm"
    "hF/kyMK0Rbt7yKZZg0qOlKz4skT1P/UDGAWDyP4vxncXlOW7ZNsv7PXlkwrdTgPEaYdO6uJ4m3Cs79s/"
    "ntJvh0fH67oDJa4c1V6mxlVJsBLph655Vcs3j55foByPdft6x/y4oE+FoeXP3eHqbVXeNqd6+4MU9WyP"
    "+LJtvvao3O3JdFu3JDcZqHqUTuwb7cPD6geMj0SL/dm34xCrbZ3YpcYrJanfqJ6p2My/GW02fwPYDtZo"
)


def evidence():
    return {"evidence_ref": "evidence/verified", "evidence_sha256": "a" * 64}


def action(identifier="refill", cause="planning_underway"):
    return {"id": identifier, "cause": cause, "owner": "lead", "next_action_ref": "plan/next",
            "revisit_ref": "event/result", **evidence()}


def contract(identifier):
    return {"spec": task_spec(identifier), "acceptance_ref": "plan/acceptance",
            "verification_ref": "plan/verification", "frozen_inputs_ref": "plan/inputs",
            "owned_paths": ["src/" + identifier], "unit_ids": ["unit-a"]}


def unit(status="not-started"):
    return {"id": "unit-a", "definition_sha256": "b" * 64, "status": status, **evidence()}


class OrchestrationTests(QueueFixture):
    def test_long_cycle_history_roundtrips_above_sixteen_mib_without_erasure(self):
        units = [{**unit("unassessed"), "id": f"unit-{index}"} for index in range(512)]
        history = {"receipts": [
            {"result": {"status": "orchestration_recorded", "operation": "close-cycle",
                        "payload": {"actions": [], "units": units}}}
            for _ in range(160)]}
        before = queue.encoded(history)
        self.assertGreater(len(before), 16 * 1024 * 1024)
        self.assertLess(len(before), 32 * 1024 * 1024)
        packed = queue.storage_encoded(history)
        self.assertLess(len(packed), queue.MAX_BYTES - queue.CLEANUP_BYTES)
        restored = queue.storage_decoded(json.loads(packed))
        self.assertEqual(queue.encoded(restored), before)
        self.assertEqual(queue.encoded(history), before)
        self.assertEqual(len(restored["receipts"]), 160)
        restored["receipts"][-1]["result"]["payload"]["units"][0]["status"] = "partial"
        self.assertEqual(restored["receipts"][0]["result"]["payload"]["units"][0]["status"],
                         "unassessed")

    def test_large_history_recovers_physical_claim_reserve_without_losing_history(self):
        request, result = self.storage_history(count=3, width=128)
        before = queue.encoded(self.state)
        literal = queue.storage_encoded(self.state)
        physical_limit = len(literal) + queue.CLEANUP_BYTES + queue.CLAIM_BYTES - 1
        with patch.object(queue, "MAX_BYTES", physical_limit):
            self.assertEqual(self.summary()["storage"]["claim_slots"], 0)
            with patch.object(queue, "_COMPRESS_AT_BYTES", 0, create=True):
                raw = queue.storage_encoded(self.state)
                self.assertLess(len(raw), len(literal))
                self.assertGreater(self.summary()["storage"]["claim_slots"], 0)
                self.state = queue.storage_decoded(json.loads(raw))
                self.assertEqual(queue.encoded(self.state), before)
                replay = self.apply_request(request, expected=self.state["revision"] - 1)
                self.assertEqual(replay, {**result, "replayed": True, "dispatch_allowed": False})
                self.assertEqual(queue.encoded(self.state), before)

    def test_compressed_storage_has_one_bounded_canonical_stream(self):
        self.storage_history()
        raw = queue.storage_encoded(self.state)

        def frame(payload):
            return {"storage": "implement-ready-queue-zlib-v1",
                    "payload": base64.b64encode(payload).decode("ascii")}

        compressed = zlib.compress(raw)
        good = frame(compressed)
        self.assertEqual(queue.storage_decoded(good), self.state)
        malformed = [
            {**good, "extra": 1}, {**good, "storage": "unknown"},
            {**good, "payload": None}, {**good, "payload": "é"},
            {**good, "payload": good["payload"] + "!"},
            frame(b"invalid"), frame(compressed[:-1]), frame(compressed + b"tail"),
            frame(compressed + compressed), frame(zlib.compress(queue.encoded(good))),
            frame(zlib.compress(raw + b" ")), frame(zlib.compress(b'{"a":1,"a":2}')),
            frame(zlib.compress(b'{"a":NaN}')), frame(zlib.compress(b'[]')),
        ]
        for index, candidate in enumerate(malformed):
            with self.subTest(index=index), self.assertRaises(queue.QueueError):
                queue.storage_decoded(candidate)
        bad_row = json.loads(raw)
        closes = [i for i, item in enumerate(bad_row["receipts"])
                  if item["result"].get("operation") == "close-cycle"]
        bad_row["receipts"][closes[-1]]["result"]["payload"]["units"][0] = {"$repeat": [9999, 0]}
        with self.assertRaises(queue.QueueError):
            queue.storage_decoded(frame(zlib.compress(queue.encoded(bad_row))))
        with (patch.object(queue, "MAX_BYTES", len(queue.encoded(good)) - 1),
              self.assertRaises(queue.QueueError)):
            queue.storage_decoded(good)
        with patch.object(queue, "MAX_LOGICAL_BYTES", len(raw) - 1), self.assertRaises(queue.QueueError):
            queue.storage_decoded(good)
        # A small compressed stream cannot bypass either decompression or row expansion bounds.
        with patch.object(queue, "MAX_LOGICAL_BYTES", len(raw) + 1):
            with self.assertRaises(queue.QueueError):
                queue.storage_decoded(frame(zlib.compress(b" " * (len(raw) + 2))))
            with self.assertRaises(queue.QueueError):
                queue.storage_decoded(good)

    def test_storage_does_not_use_a_larger_frame(self):
        small = {"receipts": [{"result": {}}]}
        with patch.object(queue, "_COMPRESS_AT_BYTES", 0):
            self.assertEqual(queue.storage_encoded(small), queue.encoded(small))

    def storage_history(self, count=3, width=2):
        self.put()
        catalog = [{"id": f"unit-{index}", "definition_sha256": "b" * 64} for index in range(width)]
        units = [{**item, "status": "unassessed", **evidence()} for item in catalog]
        for _ in range(count):
            request = self.request("open-cycle", trigger="result", heartbeat_token=None,
                                   backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                   eligible_areas=[], unit_catalog=catalog)
            self.apply_request(request)
            self.reconcile()
            last, result = self.close_cycle(request["request_id"], [action(cause="scope_review")], units)
        return last, result

    def test_repeated_cycle_history_stays_within_bounded_storage(self):
        with patch.object(queue, "MAX_BYTES", 256 * 1024):
            self.storage_history(count=8, width=128)
            self.assertGreater(len(queue.encoded(self.state)), queue.MAX_BYTES)
            before = deepcopy(self.state)
            raw = queue.storage_encoded(self.state)
            self.assertLess(len(raw), queue.MAX_BYTES - queue.CLEANUP_BYTES)
            decoded = queue.storage_decoded(json.loads(raw))
            self.assertEqual(decoded, before)
            self.assertEqual(self.state, before)
            self.assertEqual(len(decoded["receipts"]), 33)
            self.assertEqual(self.summary()["storage"]["bytes"], len(raw))

    def test_storage_roundtrip_replay_and_decoded_rows_are_independent(self):
        request, result = self.storage_history()
        before = deepcopy(self.state)
        raw = queue.storage_encoded(self.state)
        decoded = queue.storage_decoded(json.loads(raw))
        self.assertEqual(decoded, before)
        self.assertEqual(queue.storage_encoded(decoded), raw)
        self.state = decoded
        replay = self.apply_request(request, expected=self.state["revision"] - 1)
        self.assertEqual(replay, {**result, "replayed": True, "dispatch_allowed": False})
        self.assertEqual(self.state, before)
        closes = queue._records(decoded, "close-cycle")
        closes[1]["result"]["payload"]["units"][0]["status"] = "partial"
        self.assertEqual(closes[0]["result"]["payload"]["units"][0]["status"], "unassessed")
        self.assertEqual(closes[2]["result"]["payload"]["units"][0]["status"], "unassessed")

    def test_storage_encoding_matches_json_values_with_shared_input_objects(self):
        self.storage_history()
        closes = queue._records(self.state, "close-cycle")
        closes[-1]["result"]["payload"]["units"] = closes[0]["result"]["payload"]["units"]
        before = queue.encoded(self.state)
        decoded = queue.storage_decoded(json.loads(queue.storage_encoded(self.state)))
        self.assertEqual(queue.encoded(decoded), before)
        self.assertEqual(queue.encoded(self.state), before)

    def test_storage_rejects_invalid_reference_targets_and_shapes(self):
        self.storage_history()
        packed = json.loads(queue.storage_encoded(self.state))
        indexes = [i for i, item in enumerate(packed["receipts"]) if item["result"].get("operation") == "close-cycle"]
        first, second, third = indexes
        for reference in ([second, 0], [third, 0], [-1, 0], [first, -1], [first, 99],
                          [True, 0], [first, False], [first, 0, 0], "wrong", [second - 1, 0]):
            candidate = deepcopy(packed)
            candidate["receipts"][second]["result"]["payload"]["units"][0] = {"$repeat": reference}
            with self.subTest(reference=reference), self.assertRaises(queue.QueueError):
                queue.storage_decoded(candidate)
        candidate = deepcopy(packed)
        candidate["receipts"][third]["result"]["payload"]["units"][0] = {"$repeat": [second, 0]}
        with self.assertRaises(queue.QueueError):  # Reference chains are forbidden.
            queue.storage_decoded(candidate)
        for bad in ({"$repeat": [first, 0], "extra": 1}, {"id": ["nested"]}, {"id": "x" * 10000}):
            candidate = deepcopy(packed)
            candidate["receipts"][second]["result"]["payload"]["units"][0] = bad
            with self.subTest(bad=list(bad)), self.assertRaises(queue.QueueError):
                queue.storage_decoded(candidate)

    def test_storage_references_never_enter_requests_or_other_fields(self):
        self.storage_history()
        prior = deepcopy(self.state)
        with self.assertRaises(queue.QueueError):
            self.apply("open-cycle", trigger="result", heartbeat_token=None,
                       backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                       eligible_areas=[], unit_catalog=[{"$repeat": [1, 0]}])
        self.assertEqual(self.state, prior)
        packed = json.loads(queue.storage_encoded(prior))
        packed["plan_sha256"] = {"$repeat": [1, 0]}
        with self.assertRaises(queue.QueueError):
            queue.validate(queue.storage_decoded(packed), self.identity)

    def test_expansion_budget_preserves_cleanup_and_claim_reserves(self):
        self.storage_history()
        packed = json.loads(queue.storage_encoded(self.state))
        logical = len(queue.encoded(self.state))
        with patch.object(queue, "MAX_LOGICAL_BYTES", logical - 1):
            with self.assertRaises(queue.QueueError):
                queue.storage_decoded(packed)
            with self.assertRaises(queue.QueueError):
                queue.storage_encoded(self.state)
        with patch.object(queue, "MAX_LOGICAL_BYTES", logical + queue.CLEANUP_BYTES + 1):
            self.assertEqual(self.summary()["storage"]["claim_slots"], 0)
            self.assertEqual(self.summary()["storage"]["logical_bytes"], logical)
            self.reject("open-cycle", trigger="result", heartbeat_token=None,
                        backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                        eligible_areas=[], unit_catalog=[{"id": "unit-0", "definition_sha256": "b" * 64},
                                                       {"id": "unit-1", "definition_sha256": "b" * 64}])

    def initialize(self):
        self.put(task_spec("planner", kind="planning"))
        self.reconcile()

    def assign(self, task_id="planner", area="area-a"):
        if not queue._records(self.state, "open-cycle"):
            self.open_cycle()
        self.apply("assign-planner", task_id=task_id, area_id=area, unit_ids=["unit-a"], **evidence())

    def open_cycle(self, token=None, areas=None, trigger="result"):
        request = self.request("open-cycle", trigger="heartbeat" if token else trigger, heartbeat_token=token,
                               backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                               eligible_areas=["area-a"] if areas is None else areas,
                               unit_catalog=[{"id": "unit-a", "definition_sha256": "b" * 64}])
        self.apply_request(request)
        return request["request_id"]

    def test_resume_releases_only_pauses_and_requires_new_observations(self):
        paused = task_spec("resume-me", hold="pause", attempt_limit=2)
        held = task_spec("other", hold="pause-until-approved")
        self.put(paused, held, task_spec("child", hold="pause", depends_on=["other"]),
                 task_spec("old", hold="pause", base_id="a" * 40))
        self.reconcile()
        cycle = self.open_cycle(trigger="resume")
        revision = self.state["revision"]
        self.assertIsNone(self.summary()["counts"]["ready_coding"])
        self.reject("claim", task_id="resume-me", worker_id=None)
        self.reconcile(native=False)
        self.reject("claim", task_id="resume-me", worker_id=None)
        self.reconcile()
        tasks = self.state["tasks"]
        self.assertEqual(tasks["resume-me"]["spec"], {**paused, "hold": None})
        self.assertEqual(tasks["resume-me"]["replans"], [
            {"prior_spec_sha256": queue.digest(paused), "reason_ref": "resume/" + cycle, "revision": revision}])
        self.assertEqual(tasks["other"]["spec"], held)
        self.assertEqual(tasks["other"]["replans"], [])
        view = self.summary()
        self.assertEqual(view["dispatchable_ids"], ["resume-me"])
        reasons = {row["id"]: row["readiness_reason"] for row in view["tasks"]}
        self.assertEqual(reasons, {"resume-me": None, "other": "held", "child": "dependency_unaccepted",
                                   "old": "base_stale"})
        self.assertTrue(self.apply("claim", task_id="resume-me", worker_id=None)["dispatch_allowed"])

    def test_resume_keeps_budget_and_history_and_replay_does_not_release_again(self):
        spec = task_spec("limited", attempt_limit=1)
        self.put(spec)
        self.reconcile()
        self.propose("limited")
        self.apply("replan", task_id="limited", reason_ref="pause/first", spec={**spec, "hold": "pause"})
        prior = deepcopy(self.state)
        request = self.request("open-cycle", trigger="resume", heartbeat_token=None,
                               backlog_ref="plan/backlog", backlog_sha256="c" * 64, eligible_areas=[],
                               unit_catalog=[{"id": "unit-a", "definition_sha256": "b" * 64}])
        self.apply_request(request)
        self.reconcile()
        self.assertEqual(self.state["tasks"]["limited"]["attempts"], prior["tasks"]["limited"]["attempts"])
        self.assertEqual(self.summary()["tasks"][0]["readiness_reason"], "attempt_budget")
        self.reject("claim", task_id="limited", worker_id=None)
        self.apply("replan", task_id="limited", reason_ref="pause/again", spec={**spec, "hold": "pause"})
        before = deepcopy(self.state)
        self.assertFalse(self.apply_request(request, expected=prior["revision"])["dispatch_allowed"])
        self.assertEqual(self.state, before)

    def test_resume_does_not_mask_other_prerequisites_or_change_terminal_results(self):
        self.put(task_spec("manual", hold="missing-input", depends_on=["paused"]),
                 task_spec("paused", hold="pause"), task_spec("retired", hold="pause"))
        self.reconcile()
        self.apply("retire", task_id="retired", **evidence())
        retired = deepcopy(self.state["tasks"]["retired"])
        self.open_cycle(trigger="resume")
        self.reconcile()
        view = {row["id"]: row for row in self.summary()["tasks"]}
        self.assertEqual(view["manual"]["hold"], "missing-input")
        self.assertEqual(view["manual"]["prerequisite_reason"], "dependency_unaccepted")
        self.assertEqual(self.state["tasks"]["retired"], retired)

    def test_non_resume_cycles_preserve_pause(self):
        self.put(task_spec("item", hold="pause"))
        self.open_cycle()
        self.reconcile()
        self.assertEqual(self.summary()["counts"]["ready_coding"], 0)
        self.reject("claim", task_id="item", worker_id=None)

    def test_resume_preserves_unknown_workers_and_full_replan_history(self):
        spec = task_spec("full", hold="pause")
        self.put(spec, task_spec("other", hold="pause"))
        with patch.object(queue, "MAX_REPLANS", 1):
            self.apply("replan", task_id="full", reason_ref="review/previous", spec=spec)
            self.reconcile([{"id": "worker", "state": "active"}])
            before = deepcopy(self.state["tasks"]["full"])
            self.open_cycle(trigger="resume")
            self.reconcile()
            self.assertEqual(self.state["tasks"]["full"], before)
            self.assertIsNone(self.state["tasks"]["other"]["spec"]["hold"])
            self.reject("claim", task_id="other", worker_id=None)
            self.reconcile([{"id": "worker", "state": "quiescent"}])
            self.assertEqual(self.summary()["dispatchable_ids"], ["other"])

    def close_cycle(self, cycle, actions, units=None, resolved=None):
        request = self.request("close-cycle", cycle_id=cycle, report_ref="evidence/report", report_sha256="d" * 64,
                               actions=actions, resolved=resolved or [], units=[unit()] if units is None else units)
        result = self.apply_request(request)
        return request, result

    def submit(self, *contracts):
        request = self.request("submit-plan", task_id="planner", token=self.state["tasks"]["planner"]["attempts"][-1]["id"],
                               contracts=list(contracts), blockers=[])
        self.apply_request(request)
        return request

    def open_incident_fixture(self):
        catalog = [{"id": f"criterion-{i}", "unit_id": f"unit-{i}", "definition_sha256": "c" * 64}
                   for i in range(129)]
        units = [{**unit("partial"), "id": row["unit_id"]} for row in catalog]
        holds = [{"task_id": f"parked-{i}", "criterion_id": row["id"]} for i, row in enumerate(catalog[:37])]
        self.put(*(task_spec(hold["task_id"], hold="external-input",
                             criterion_pins={hold["criterion_id"]: "c" * 64}) for hold in holds))
        cycle = self.request("open-cycle", trigger="start", heartbeat_token=None,
                             backlog_ref="design/review", backlog_sha256="d" * 64, eligible_areas=[],
                             unit_catalog=[{"id": u["id"], "definition_sha256": u["definition_sha256"]} for u in units],
                             criterion_catalog=catalog)
        self.apply_request(cycle)
        self.reconcile()
        rows = [{"id": row["id"], "disposition": "external", "owner": "external:publisher",
                 "next_action_ref": "input/signed-release", "revisit_ref": "event/release", **evidence()}
                for row in catalog]
        return cycle, units, rows, holds

    def test_all_129_external_units_and_37_held_tasks_allow_a_quiescent_stop(self):
        cycle, units, rows, holds = self.open_incident_fixture()
        parked = deepcopy(self.state["tasks"])
        self.apply("close-cycle", cycle_id=cycle["request_id"], report_ref="evidence/external-prerequisites",
                   report_sha256="d" * 64, actions=[action(cause="backlog_exhausted")], resolved=[],
                   units=units, criterion_coverage=rows, external_tasks=holds)
        assessed = queue.orchestration_summary(self.state)
        self.assertEqual(assessed["progress"]["counts"]["partial"], 129)
        self.assertEqual(assessed["criterion_coverage"]["external"], 129)
        self.assertEqual(len(parked), 37)
        self.assertEqual(self.state["tasks"], parked)
        self.assertIsNone(queue.voluntary_stop(self.state, identity=self.identity, epoch=self.epoch,
                                               generation=self.generation, now=self.now))

    def test_whole_scope_required_before_voluntary_exhaustion(self):
        cycle, units, rows, holds = self.open_incident_fixture()
        local = cycle["payload"]["criterion_catalog"][-1]
        parked = deepcopy(self.state["tasks"])
        close = self.request("close-cycle", cycle_id=cycle["request_id"], report_ref="evidence/report",
                             report_sha256="d" * 64, actions=[action(cause="backlog_exhausted")],
                             resolved=[], units=units, criterion_coverage=rows[:-1], external_tasks=holds)
        with self.assertRaisesRegex(ValueError, "coverage is incomplete"):
            self.apply_request(close)
        lead = {**rows[-1], "disposition": "lead", "owner": "lead", "next_action_ref": "design/local-verifier"}
        close["payload"]["criterion_coverage"] = [*rows[:-1], lead]
        with self.assertRaisesRegex(ValueError, "actionable criteria"):
            self.apply_request(close)
        close["payload"]["actions"] = [action(cause="criterion_work")]
        self.apply_request(close)
        self.assertEqual(queue.voluntary_stop(self.state, identity=self.identity, epoch=self.epoch,
                                              generation=self.generation, now=self.now), queue.VOLUNTARY_REASONS["lead"])
        self.assertEqual(queue.orchestration_summary(self.state)["criterion_coverage"],
                         {"total": 129, "external": 128, "lead": 1, "verified": 0, "task": 0, "plan": 0})
        self.assertEqual(queue.orchestration_summary(self.state)["progress"]["counts"]["partial"], 129)
        debt = self.coordination()
        self.assertEqual(debt["counts"]["lead"], 1)
        self.assertEqual(debt["counts"]["unblock"], 0)
        self.assertIn({"task_id": rows[-1]["id"], "operation": "perform-lead-action"}, debt["next_actions"])
        cycle = self.request("open-cycle", **{**cycle["payload"], "trigger": "result", "eligible_areas": ["local"]})
        self.apply_request(cycle)
        self.put(task_spec("planner", kind="planning"))
        self.reconcile()
        self.apply("assign-planner", task_id="planner", area_id="local", unit_ids=[local["unit_id"]], **evidence())
        planner = self.apply("claim", task_id="planner", worker_id=None)
        self.apply("bind", task_id="planner", token=planner["token"], worker_id="planner-worker")
        self.reconcile([{"id": "planner-worker", "state": "active"}])
        self.apply("close-cycle", **{**close["payload"], "cycle_id": cycle["request_id"],
                   "actions": [action(cause="planning_underway")], "criterion_coverage": [
                       *rows[:-1], {**lead, "disposition": "plan", "next_action_ref": "local"}]})

        cycle = self.request("open-cycle", **{**cycle["payload"], "eligible_areas": []})
        self.apply_request(cycle)
        self.reconcile([{"id": "planner-worker", "state": "quiescent"}])
        self.apply("settle", task_id="planner", token=planner["token"], outcome="proposed",
                   quiescence_ref="evidence/planner-joined", unlaunched=False, **evidence())
        proposal = self.submit({**contract("local-verifier"), "unit_ids": [local["unit_id"]], "criterion_ids": [local["id"]]})
        self.apply("accept", task_id="planner", base_id=_fixture.BASE, **evidence())
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="accept", **evidence())
        self.assertEqual(self.summary()["dispatchable_ids"], ["local-verifier"])
        worker = self.apply("claim", task_id="local-verifier", worker_id=None)
        self.apply("bind", task_id="local-verifier", token=worker["token"], worker_id="implementer")
        self.assertEqual(self.state["tasks"]["local-verifier"]["state"], "running")
        self.assertEqual({key: self.state["tasks"][key] for key in parked}, parked)
        self.reconcile([{"id": "implementer", "state": "quiescent"}])
        self.apply("settle", task_id="local-verifier", token=worker["token"], outcome="proposed",
                   quiescence_ref="evidence/implementer-joined", unlaunched=False, **evidence())
        self.apply("accept", task_id="local-verifier", base_id=_fixture.BASE, **evidence())
        accepted = {**lead, "disposition": "verified", "next_action_ref": "evidence/accepted-verifier"}
        close = self.request("close-cycle", **{**close["payload"], "cycle_id": cycle["request_id"],
                             "actions": [action(cause="backlog_exhausted")], "criterion_coverage": [*rows[:-1], accepted],
                             "units": [*units[:-1], {**units[-1], "status": "complete"}],
                             "external_tasks": holds[:-1]})
        with self.assertRaisesRegex(ValueError, "undispositioned task remains"):
            self.apply_request(close)
        close["payload"]["external_tasks"] = [*holds[:-1], {**holds[-1], "criterion_id": rows[-2]["id"]}]
        with self.assertRaisesRegex(ValueError, "task does not own"):
            self.apply_request(close)
        close["payload"]["external_tasks"] = holds
        self.apply_request(close)
        self.assertEqual({key: self.state["tasks"][key] for key in parked}, parked)
        self.assertIsNone(queue.voluntary_stop(self.state, identity=self.identity, epoch=self.epoch,
                                               generation=self.generation, now=self.now))
        self.assertEqual(queue.storage_decoded(json.loads(queue.storage_encoded(self.state))), self.state)
        self.now += queue.FRESH_SECONDS + 1
        self.assertEqual(queue.voluntary_stop(self.state, identity=self.identity, epoch=self.epoch,
                                              generation=self.generation, now=self.now), queue.VOLUNTARY_REASONS["stale_roster"])

    def test_reviewed_catalog_rebinds_planner_contract_and_changed_criterion(self):
        self.initialize()
        rows = [{"id": "c1", "unit_id": "unit-a", "definition_sha256": "a" * 64},
                {"id": "c2", "unit_id": "unit-a", "definition_sha256": "b" * 64}]
        basis = {"trigger": "start", "heartbeat_token": None, "backlog_ref": "design/review",
                 "backlog_sha256": "d" * 64, "eligible_areas": ["area-a"], "criterion_catalog": rows,
                 "unit_catalog": [{"id": "unit-a", "definition_sha256": "b" * 64}]}
        cycle = self.request("open-cycle", **basis)
        self.apply_request(cycle)
        self.assign()
        self.propose("planner")
        with self.assertRaisesRegex(queue.QueueError, "scope"):
            self.submit({**contract("code-a"), "criterion_ids": ["wrong"]})
        proposal = self.submit({**contract("code-a"), "criterion_ids": ["c1"]})
        self.apply("accept", task_id="planner", base_id=_fixture.BASE, **evidence())
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="accept", **evidence())
        task = self.state["tasks"]["code-a"]["spec"]
        self.assertEqual(task["criterion_pins"], {"c1": "a" * 64})
        self.assertIn("code-a", self.summary()["dispatchable_ids"])
        self.apply("replan", task_id="code-a", reason_ref="evidence/park", spec={**task, "hold": "dependency"})
        self.reconcile()
        coverage = [{"id": "c1", "disposition": "task", "owner": "lead", "next_action_ref": "code-a",
                     "revisit_ref": "event/input", **evidence()},
                    {"id": "c2", "disposition": "lead", "owner": "lead", "next_action_ref": "review/c2",
                     "revisit_ref": "event/result", **evidence()}]
        close = self.request("close-cycle", cycle_id=cycle["request_id"], report_ref="evidence/report",
                             report_sha256="d" * 64, units=[unit("partial")], criterion_coverage=coverage,
                             resolved=[], actions=[action(cause="criterion_work"), action("plan:area-a", "dependency")])
        self.apply_request(close)
        changed = {**basis, "trigger": "resume", "backlog_sha256": "e" * 64,
                   "criterion_catalog": [{**rows[0], "definition_sha256": "f" * 64}], "eligible_areas": []}
        with self.assertRaisesRegex(queue.QueueError, "retirement evidence"):
            self.apply("open-cycle", **changed)
        changed["retired_criteria"] = [{"id": "c2", **evidence()}]
        self.now += queue.FRESH_SECONDS + 1
        with self.assertRaisesRegex(queue.QueueError, "reconciliation required"):
            self.apply("open-cycle", **changed)
        self.reconcile()
        self.apply("open-cycle", **changed)
        self.reconcile()
        self.apply("replan", task_id="code-a", reason_ref="evidence/unpark", spec={**task, "hold": None})
        self.assertFalse(self.summary()["dispatchable_ids"])
        self.reject("claim", task_id="code-a", worker_id=None)
        self.apply("replan", task_id="code-a", reason_ref="evidence/reviewed", spec={
            **task, "hold": None, "criterion_pins": {"c1": "f" * 64}})
        self.propose("code-a")
        self.apply("accept", task_id="code-a", base_id=_fixture.BASE, **evidence())
        self.assertEqual(self.state["tasks"]["code-a"]["state"], "accepted")

    def test_legacy_full_buffer_still_cannot_establish_exhaustion(self):
        self.put(*(task_spec(f"task-{i}") for i in range(queue.READY_TARGET)))
        cycle = self.open_cycle(areas=[])
        self.reconcile()
        self.assertEqual(self.summary()["shortfall"], 0)
        with self.assertRaisesRegex(queue.QueueError, "whole-scope coverage"):
            self.close_cycle(cycle, [action(cause="backlog_exhausted"), action("dispatch", "orchestration_failure")])

    def test_new_generation_cannot_dispatch_or_accept_stale_planner_contract(self):
        self.initialize()
        catalog = [{"id": "c", "unit_id": "unit-a", "definition_sha256": "a" * 64}]
        basis = {"trigger": "start", "heartbeat_token": None, "backlog_ref": "design/review",
                 "backlog_sha256": "d" * 64, "eligible_areas": ["area-a"], "criterion_catalog": catalog,
                 "unit_catalog": [{"id": "unit-a", "definition_sha256": "b" * 64}]}
        cycle = self.request("open-cycle", **basis)
        self.apply_request(cycle)
        self.assign()
        self.propose("planner")
        proposal = self.submit({**contract("code-a"), "criterion_ids": ["c"]})
        self.apply("accept", task_id="planner", base_id=_fixture.BASE, **evidence())
        self.put(task_spec("existing", criterion_pins={"c": "a" * 64}))
        self.epoch, self.generation = "3" * 32, "4" * 32
        self.reconcile()
        self.reject("claim", task_id="existing", worker_id=None)
        decide = {"proposal_id": proposal["request_id"], "decision": "accept", **evidence()}
        with self.assertRaisesRegex(queue.QueueError, "review the design on resume"):
            self.apply("decide-plan", **decide)
        without_catalog = {k: v for k, v in basis.items() if k != "criterion_catalog"}
        self.reject("open-cycle", **{**without_catalog, "trigger": "resume"})
        changed = {**basis, "trigger": "resume", "backlog_sha256": "e" * 64,
                   "criterion_catalog": [{**catalog[0], "definition_sha256": "b" * 64}]}
        self.apply("open-cycle", **changed)
        self.reconcile()
        with self.assertRaisesRegex(queue.QueueError, "criteria changed"):
            self.apply("decide-plan", **decide)
        self.assertNotIn("code-a", self.state["tasks"])
        with patch.object(queue, "ARCHIVE_RECEIPTS", self.state["revision"]):
            _, retained = queue._archive_closure(self.state, None)
        self.assertIn(cycle["request_id"], retained)
        self.assertIn(proposal["request_id"], retained)
        self.apply("decide-plan", **{**decide, "decision": "correct"})

    def test_historical_external_proposal_retains_its_original_output_until_acceptance(self):
        legacy = task_spec("draft")
        self.put(legacy)
        self.reconcile()
        self.propose("draft")
        original = deepcopy(self.state["tasks"]["draft"])
        catalog = [{"id": "composition", "unit_id": "unit-a", "definition_sha256": "c" * 64}]
        cycle = self.request("open-cycle", trigger="resume", heartbeat_token=None, backlog_ref="design/review",
                             backlog_sha256="d" * 64, eligible_areas=[], criterion_catalog=catalog,
                             unit_catalog=[{"id": "unit-a", "definition_sha256": "b" * 64}])
        self.apply_request(cycle)
        self.reconcile()
        row = {"id": "composition", "disposition": "external", "owner": "external:producer",
               "next_action_ref": "input/release", "revisit_ref": "event/release", **evidence()}
        hold = {"task_id": "draft", "criterion_id": "composition"}
        close = self.request("close-cycle", cycle_id=cycle["request_id"], report_ref="evidence/report",
                             report_sha256="d" * 64, units=[unit("partial")], criterion_coverage=[row],
                             resolved=[], actions=[action(cause="backlog_exhausted"),
                                                   action("accept:draft", "acceptance_overdue")], external_tasks=[hold])
        with self.assertRaisesRegex(queue.QueueError, "original contract and output"):
            self.apply_request(close)
        hold.update(contract_sha256=legacy["contract_sha256"], output_sha256=original["result"]["evidence_sha256"])
        self.apply_request(close)
        self.assertIsNone(queue.voluntary_stop(self.state, identity=self.identity, epoch=self.epoch,
                                               generation=self.generation, now=self.now))
        self.assertEqual(self.coordination()["counts"]["decide"], 0)
        self.assertEqual(self.state["tasks"]["draft"], original)
        self.apply("accept", task_id="draft", base_id=_fixture.BASE, **evidence())
        self.assertEqual(self.state["tasks"]["draft"]["attempts"], original["attempts"])

    def test_legacy_cycle_can_report_but_cannot_establish_exhaustion(self):
        self.put()
        cycle = self.open_cycle(areas=[])
        self.reconcile()
        with self.assertRaisesRegex(ValueError, "whole-scope coverage"):
            self.close_cycle(cycle, [action(cause="backlog_exhausted")])
        self.close_cycle(cycle, [action(cause="scope_review")])
        self.assertIn("criterion coverage", queue.voluntary_stop(
            self.state, identity=self.identity, epoch=self.epoch, generation=self.generation, now=self.now))

    def historical_accepted_planner(self, *, assigned=True):
        """Synthetic snapshot pinned to the pre-repair canonical owner's output.

        This fixture reconstructs historical bytes only; no recovery operation
        patches task state. Production must append an ordinary submission receipt.
        """
        if not assigned:
            snapshot = json.loads(zlib.decompress(base64.b64decode(_HISTORICAL_UNASSIGNED)))
            self.assertEqual(queue.digest(snapshot), "814e4ecfbc1ff08e736e34b7ae7583e65203b1ffeda0accc313525b8c40e8142")
            self.state = snapshot["state"]
            self.now, self.sequence = snapshot["now"], snapshot["sequence"]
            self.assertEqual(queue.digest(self.state), "60a4a5a7a06e379609c9395936a5896625cab4954a2c140d741adcbfbe4a1f93")
            queue.validate(self.state, self.identity)
            return snapshot["request"], snapshot["prior"]
        self.initialize()
        self.assign()
        self.propose("planner")
        request = self.request("accept", task_id="planner", base_id=_fixture.BASE,
                               evidence_ref="evidence/accepted", evidence_sha256="9" * 64)
        prior = self.state["revision"]
        self.state["revision"] += 1
        task = self.state["tasks"]["planner"]
        task["state"] = "accepted"
        task["result"] = {**request["payload"], "output_sha256": task["attempts"][-1]["result"]["evidence_sha256"]}
        del task["result"]["task_id"]
        self.state["receipts"].append({"request_id": request["request_id"], "digest": queue.digest(request),
                                       "expected_revision": prior, "prior_revision": prior,
                                       "result": {"status": "accepted", "revision": prior + 1, "task_id": "planner"}})
        self.assertEqual(queue.digest(self.state), "6b04662b62cb77c3b5adc87d4f2bd9484acf744d15aaf2e0b1a4b2cbfff402a6")
        queue.validate(self.state, self.identity)
        return request, prior

    def test_planner_accept_requires_latest_submitted_proposal(self):
        self.initialize()
        self.assign()
        self.propose("planner")
        self.reject("accept", task_id="planner", base_id=_fixture.BASE, **evidence())

    def test_historical_accepted_planner_late_submission_is_append_only(self):
        accepted, revision = self.historical_accepted_planner()
        before = deepcopy(self.state)
        proposal = self.submit(contract("code-a"))
        self.assertEqual(self.state["tasks"], before["tasks"])
        self.assertEqual(self.state["receipts"][:-1], before["receipts"])
        self.assertEqual({k: v for k, v in self.state.items() if k not in {"receipts", "revision"}},
                         {k: v for k, v in before.items() if k not in {"receipts", "revision"}})
        self.assertEqual(self.state["revision"], before["revision"] + 1)
        self.assertEqual(self.state["receipts"][-1]["result"]["operation"], "submit-plan")
        self.assertFalse(self.state["receipts"][-1]["result"].get("dispatch_allowed", False))
        self.assertNotIn("code-a", self.state["tasks"])
        replay = self.apply_request(accepted, expected=revision)
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["dispatch_allowed"])
        replay = self.apply_request(proposal, expected=before["revision"])
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["dispatch_allowed"])

    def test_milestone_completion_requires_planner_submission_and_decision(self):
        self.historical_accepted_planner()
        self.assertFalse(queue.milestone_complete(self.state))
        proposal = self.submit(contract("code-a"))
        self.assertFalse(queue.milestone_complete(self.state))
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="reject", **evidence())
        self.assertFalse(queue.milestone_complete(self.state))  # Planner settlement alone cannot close the objective.

    def test_historical_accepted_planner_has_submission_debt(self):
        self.historical_accepted_planner()
        before = deepcopy(self.state)
        debt = self.coordination()
        self.assertEqual(debt["counts"]["decide"], 1)
        self.assertEqual(debt["counts"]["plan"], 0)
        self.assertIn({"task_id": "planner", "operation": "submit-plan"}, debt["next_actions"])
        self.assertEqual(self.state, before)
        self.assertEqual(self.state["tasks"]["planner"]["state"], "accepted")

    def test_historical_unassigned_planner_has_no_proposal_delivery_obligation(self):
        with patch.object(queue, "apply", side_effect=AssertionError("historical fixture invoked current admission")):
            self.historical_accepted_planner(assigned=False)
        before = deepcopy(self.state)
        debt = self.coordination()
        self.assertEqual(debt["counts"]["decide"], 0)
        self.assertNotIn({"task_id": "planner", "operation": "submit-plan"}, debt["next_actions"])
        self.assertEqual(self.state, before)
        cycle = self.open_cycle(areas=[])
        self.reconcile()
        self.close_cycle(cycle, [action(cause="scope_review")])

    def test_historical_accepted_planner_holds_its_area(self):
        self.historical_accepted_planner()
        self.put(task_spec("planner-two", kind="planning"))
        self.reject("assign-planner", task_id="planner-two", area_id="area-a", unit_ids=["unit-a"], **evidence())

    def test_cycle_cannot_hide_accepted_planner_delivery_debt(self):
        self.historical_accepted_planner()
        cycle = queue._records(self.state, "open-cycle")[-1]["request_id"]
        before = deepcopy(self.state)
        with self.assertRaisesRegex(queue.QueueError, "submission.*obligation"):
            self.close_cycle(cycle, [action(cause="orchestration_failure")])
        self.assertEqual(self.state, before)

    def test_old_submission_cannot_accept_a_new_planner_attempt(self):
        self.initialize()
        self.assign()
        self.propose("planner")
        old = self.submit(contract("code-a"))
        self.apply("decide-plan", proposal_id=old["request_id"], decision="correct", **evidence())
        self.apply("retry", task_id="planner", reason_ref="evidence/correction")
        self.propose("planner", worker_id="worker-b")
        self.reject("accept", task_id="planner", base_id=_fixture.BASE, **evidence())
        self.reject("submit-plan", **old["payload"])
        self.submit(contract("code-b"))
        self.accept("planner")

    def test_historical_recovery_replays_are_read_only_and_changed_replays_refuse(self):
        accepted, revision = self.historical_accepted_planner()
        before = deepcopy(self.state)
        self.assertTrue(self.apply_request(accepted, expected=revision)["replayed"])
        self.assertEqual(self.state, before)
        changed = deepcopy(accepted)
        changed["payload"]["evidence_sha256"] = "8" * 64
        with self.assertRaises(queue.QueueError):
            self.apply_request(changed, expected=revision)
        self.assertEqual(self.state, before)
        self.reject("accept", **accepted["payload"])
        proposal = self.submit(contract("code-a"))
        submitted = deepcopy(self.state)
        changed = deepcopy(proposal)
        changed["payload"]["contracts"][0]["verification_ref"] = "evidence/changed"
        with self.assertRaises(queue.QueueError):
            self.apply_request(changed, expected=before["revision"])
        self.assertEqual(self.state, submitted)
        self.reject("submit-plan", **proposal["payload"])
        self.reject("claim", task_id="code-a", worker_id=None)
        self.reject("claim", task_id="planner", worker_id=None)
        self.assertEqual(self.state, submitted)

    def test_late_submission_keeps_owner_activity_seal_and_storage_guards(self):
        accepted, revision = self.historical_accepted_planner()
        request = self.request("submit-plan", task_id="planner",
                               token=self.state["tasks"]["planner"]["attempts"][-1]["id"],
                               contracts=[contract("code-a")], blockers=[])
        kwargs = {"expected_revision": self.state["revision"], "identity": self.identity,
                  "epoch": self.epoch, "generation": self.generation, "now": self.now}
        before = deepcopy(self.state)
        for changes in ({"active": False}, {"identity": {**self.identity, "session_id": "other"}},
                        {"expected_revision": self.state["revision"] - 1}):
            with self.subTest(changes=changes), self.assertRaises(queue.QueueError):
                queue.apply(self.state, request, **{**kwargs, **changes})
            self.assertEqual(self.state, before)
        for key, limit in (("MAX_RECEIPTS", len(before["receipts"]) + queue.CLEANUP_RECEIPTS),
                           ("MAX_BYTES", len(queue.storage_encoded(before)) + queue.CLEANUP_BYTES),
                           ("MAX_LOGICAL_BYTES", len(queue.encoded(before)) + queue.CLEANUP_BYTES)):
            with self.subTest(bound=key), patch.object(queue, key, limit):
                queue.validate(self.state, self.identity)
                self.reject("submit-plan", **request["payload"])
            self.assertEqual(self.state, before)
        self.apply("seal", handoff_ref="evidence/transfer")
        self.reject("submit-plan", **request["payload"])
        sealed = deepcopy(self.state)
        unchanged, replay = queue.apply(self.state, accepted, expected_revision=revision, identity=self.identity,
                                         epoch=self.epoch, generation=self.generation, now=self.now, active=False)
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["dispatch_allowed"])
        self.assertEqual(unchanged, sealed)

    def test_submission_replay_is_readable_after_sealing_and_pause(self):
        self.historical_accepted_planner()
        revision = self.state["revision"]
        request = self.submit(contract("code-a"))
        self.apply("seal", handoff_ref="evidence/transfer")
        before = deepcopy(self.state)
        unchanged, replay = queue.apply(self.state, request, expected_revision=revision, identity=self.identity,
                                         epoch=self.epoch, generation=self.generation, now=self.now, active=False)
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["dispatch_allowed"])
        self.assertEqual(unchanged, before)

    def test_late_submission_rejects_wrong_token_units_and_malformed_payloads(self):
        self.historical_accepted_planner()
        payload = {"task_id": "planner", "token": self.state["tasks"]["planner"]["attempts"][-1]["id"],
                   "contracts": [contract("code-a")], "blockers": []}
        excess = contract("code-a")
        excess["unit_ids"] = ["unit-other"]
        for changes in ({"token": "0" * 32}, {"contracts": [excess]}, {"contracts": []},
                        {"contracts": [contract("code-a"), contract("code-a")]},
                        {"contracts": [contract("code-" + str(i)) for i in range(4)]}, {"unexpected": True}):
            with self.subTest(changes=changes):
                self.reject("submit-plan", **{**payload, **changes})

    def test_late_submission_requires_assignment_and_original_accepted_output(self):
        self.historical_accepted_planner(assigned=False)
        payload = {"task_id": "planner", "token": self.state["tasks"]["planner"]["attempts"][-1]["id"],
                   "contracts": [contract("code-a")], "blockers": []}
        with self.assertRaisesRegex(queue.QueueError, "missing assignment"):
            self.apply("submit-plan", **payload)
        self.setUp()
        self.historical_accepted_planner()
        self.state["tasks"]["planner"]["result"]["output_sha256"] = "0" * 64
        self.reject("submit-plan", task_id="planner", token=self.state["tasks"]["planner"]["attempts"][-1]["id"],
                    contracts=[contract("code-a")], blockers=[])

    def test_accepted_coding_task_cannot_deliver_planning_contracts(self):
        self.put(task_spec("code"))
        self.reconcile()
        self.propose("code")
        self.accept("code")
        self.reject("submit-plan", task_id="code", token=self.state["tasks"]["code"]["attempts"][-1]["id"],
                    contracts=[contract("code-a")], blockers=[])

    def test_late_delivery_requires_separate_current_base_decision_and_claim(self):
        self.historical_accepted_planner()
        self.reconcile(base_id="c" * 40)
        proposal = self.submit(contract("code-a"))
        self.assertNotIn("code-a", self.state["tasks"])
        self.reject("claim", task_id="code-a", worker_id=None)
        self.reject("decide-plan", proposal_id=proposal["request_id"], decision="accept", **evidence())
        self.reconcile()
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="accept", **evidence())
        self.assertEqual(self.state["tasks"]["code-a"]["state"], "queued")
        self.assertEqual(self.state["tasks"]["code-a"]["attempts"], [])
        claim = self.apply("claim", task_id="code-a", worker_id=None)
        self.assertTrue(claim["dispatch_allowed"])

    def test_late_delivery_area_and_debt_follow_explicit_disposition(self):
        for decision in ("accept", "reject", "correct"):
            with self.subTest(decision=decision):
                self.setUp()
                self.historical_accepted_planner()
                original_debt = self.coordination()
                self.reconcile()
                self.assertEqual(self.coordination()["fingerprint"], original_debt["fingerprint"])
                self.put(task_spec("planner-two", kind="planning"))
                proposal = self.submit(contract("code-a"))
                debt = self.coordination()
                self.assertEqual(debt["counts"]["decide"], 1)
                self.assertIn({"task_id": "planner", "operation": "decide-plan"}, debt["next_actions"])
                self.assertNotIn({"task_id": "planner", "operation": "accept"}, debt["next_actions"])
                self.assertNotEqual(debt["fingerprint"], original_debt["fingerprint"])
                self.reject("assign-planner", task_id="planner-two", area_id="area-a", unit_ids=["unit-a"], **evidence())
                self.apply("decide-plan", proposal_id=proposal["request_id"], decision=decision, **evidence())
                self.assertEqual(self.coordination()["counts"]["decide"], 0)
                self.assertEqual(self.state["tasks"]["planner"]["state"], "accepted")
                self.apply("assign-planner", task_id="planner-two", area_id="area-a", unit_ids=["unit-a"], **evidence())

    def test_cycle_records_distinct_delivery_debt_and_preserves_it_until_resolution(self):
        self.historical_accepted_planner()
        cycle = queue._records(self.state, "open-cycle")[-1]["request_id"]
        for wrong in (action("accept:planner", "acceptance_overdue"), action("submit:planner", "acceptance_overdue")):
            before = deepcopy(self.state)
            with self.assertRaisesRegex(queue.QueueError, "submission.*obligation"):
                self.close_cycle(cycle, [action(cause="orchestration_failure"), wrong])
            self.assertEqual(self.state, before)
        _, closed = self.close_cycle(cycle, [action(cause="orchestration_failure"),
                                             action("submit:planner", "orchestration_failure")])
        self.assertEqual(closed["evidence"]["pending_acceptance"], [])
        self.assertTrue(closed["evidence"]["failed"])
        self.assertEqual(self.coordination()["counts"]["decide"], 1)
        proposal = self.submit(contract("code-a"))
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="reject", **evidence())
        cycle = self.open_cycle()
        self.reconcile()
        with self.assertRaisesRegex(queue.QueueError, "unfinished actions"):
            self.close_cycle(cycle, [action(cause="orchestration_failure")])
        self.close_cycle(cycle, [action(cause="orchestration_failure")],
                         resolved=[{"id": "submit:planner", **evidence()}])

    def test_lead_fallback_after_cancelled_review_and_candidate_drift(self):
        self.put(task_spec("old"))
        self.reconcile()
        self.reject("prepare-delivery", inventory_sha256="f" * 64, planners=list("abcde"))
        self.apply("prepare-delivery", inventory_sha256="f" * 64, planners=["planner"])
        self.put(task_spec("planner", kind="planning", write_keys=[]))
        self.assign()
        claim = self.apply("claim", worker_id=None, task_id="planner")
        self.reject("freeze-delivery", drafts_sha256="b" * 64)
        self.reconcile()
        self.apply("settle", task_id="planner", token=claim["token"], outcome="cancelled",
                   quiescence_ref="evidence/not-started", unlaunched=True, **evidence())
        self.apply("freeze-delivery", drafts_sha256="b" * 64)
        self.reject("refresh-delivery", previous_sha256="a" * 64, drafts_sha256="c" * 64, **evidence())
        self.apply("refresh-delivery", previous_sha256="b" * 64, drafts_sha256="c" * 64, **evidence())
        self.assertEqual(self.state["delivery"]["drafts_sha256"], "c" * 64)
        self.assertEqual(self.state["tasks"]["planner"]["state"], "cancelled")
        self.reject("claim", task_id="old", worker_id=None)

    def test_stale_delivery_proposal_retires_without_admitting_code(self):
        self.put(task_spec("old"))
        self.reconcile()
        self.apply("prepare-delivery", inventory_sha256="f" * 64, planners=["planner"])
        self.put(task_spec("planner", kind="planning", write_keys=[]))
        self.assign()
        self.propose("planner")
        proposal = self.submit(contract("after"))
        self.reconcile(base_id="a" * 40)
        self.reject("decide-plan", proposal_id=proposal["request_id"], decision="accept", **evidence())
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="reject", **evidence())
        self.apply("retire", task_id="planner", **evidence())
        self.apply("freeze-delivery", drafts_sha256="3" * 64)
        self.assertNotIn("after", self.state["tasks"])

    def test_delivery_planning_never_starts_implementation(self):
        self.put(task_spec("old"))
        self.reconcile()
        self.apply("prepare-delivery", inventory_sha256="f" * 64, planners=["planner"])
        self.reject("put", **_fixture.put_payload([task_spec("new")]))
        self.reject("put", **_fixture.put_payload([task_spec("planner", kind="planning")]))
        self.reject("claim", task_id="old", worker_id=None)
        self.put(task_spec("planner", kind="planning", write_keys=[]))
        self.assign()
        self.propose("planner")
        proposal = self.submit(contract("after"))
        self.accept("planner")
        self.reject("decide-plan", proposal_id=proposal["request_id"], decision="accept", **evidence())
        self.assertNotIn("after", self.state["tasks"])
        self.apply("freeze-delivery", drafts_sha256="3" * 64)
        self.reject("claim", task_id="old", worker_id=None)
        self.reject("seal", handoff_ref="handoff/ordinary")
        self.assertEqual(self.summary()["counts"]["dispatchable_total"], 0)
        key = "4" * 64
        self.apply("seal", handoff_ref="milestone/" + key)
        snapshot = dict(source_session=self.identity["session_id"], source_revision=self.state["revision"],
                        source_sha256=queue.digest(self.state))
        self.state = queue.restore_milestone(self.state, self.identity, snapshot, key)
        self.assertNotIn("delivery", self.state)
        self.reconcile()
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="accept", **evidence())
        self.assertIn("after", self.state["tasks"])

    def test_empty_buffer_planning_acceptance_dispatch_and_refill(self):
        self.initialize()
        cycle = self.open_cycle(token="9" * 32)
        self.assign()
        self.propose("planner")
        proposal = self.submit(contract("code-a"), contract("code-b"), contract("code-c"))
        self.assertEqual(self.summary()["counts"]["ready_coding"], 0)
        self.reject("decide-plan", proposal_id=proposal["request_id"], decision="accept", **evidence())
        self.accept("planner")
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="accept", **evidence())
        self.assertEqual(self.summary()["counts"]["ready_coding"], 3)
        for identifier in ("code-a", "code-b", "code-c"):
            self.propose(identifier, worker_id=identifier)
            self.accept(identifier)
        request, result = self.close_cycle(cycle, [action(cause="orchestration_failure")], [unit("partial")])
        self.assertEqual(len(result["evidence"]["dispatch_bindings"]), 4)
        self.assertEqual(len(result["evidence"]["accepted_tasks"]), 4)
        self.assertTrue(result["evidence"]["failed"])
        queue.cycle_for_ack(self.state, self.identity, self.epoch, self.generation, "9" * 32, request["request_id"])
        self.assertEqual(self.summary()["orchestration"]["progress"]["counts"]["complete"], 0)

    def test_missing_actions_and_unprocessed_acceptance_cannot_disappear(self):
        self.initialize()
        cycle = self.open_cycle()
        self.assign()
        self.propose("planner")
        self.submit(contract("code-a"))
        with self.assertRaisesRegex(ValueError, "obligation"):
            self.close_cycle(cycle, [action()])
        self.assertEqual(self.summary()["orchestration"]["pending_acceptance"], 1)

    def test_retirement_removes_only_its_result_debt_without_acceptance_or_launch_credit(self):
        self.put(task_spec("obsolete", attempt_limit=1), task_spec("review", kind="review"))
        cycle = self.open_cycle(areas=[])
        self.reconcile()
        self.propose("obsolete", worker_id="coder")
        self.propose("review", worker_id="reviewer")
        before = deepcopy(self.state)
        self.assertEqual(self.coordination()["counts"]["decide"], 2)
        self.apply("retire", task_id="obsolete", **evidence())
        self.assertEqual(self.coordination()["counts"]["decide"], 1)
        self.assertEqual(self.state["tasks"]["review"], before["tasks"]["review"])
        self.assertEqual(self.state["receipts"][:-1], before["receipts"])
        with self.assertRaisesRegex(ValueError, "unprocessed completion missing obligation"):
            self.close_cycle(cycle, [action(cause="scope_review")])
        _, result = self.close_cycle(cycle, [action(cause="scope_review"),
                                             action("accept:review", "acceptance_overdue")])
        self.assertEqual(result["evidence"]["pending_acceptance"], ["review"])
        self.assertEqual(result["evidence"]["accepted_tasks"], [])
        self.assertEqual(len(result["evidence"]["dispatch_bindings"]), 2)
        self.assertEqual(self.summary()["orchestration"]["progress"]["counts"]["complete"], 0)

    def historical_proposed_planner(self):
        """Recover the pre-acceptance prefix of the pinned historical fixture."""
        _, prior = self.historical_accepted_planner(assigned=False)
        self.assertEqual(self.state["receipts"][-1]["result"]["status"], "accepted")
        self.state["receipts"].pop()
        self.state["revision"] = prior
        task = self.state["tasks"]["planner"]
        task["state"], task["result"] = "proposed", deepcopy(task["attempts"][-1]["result"])
        queue.validate(self.state, self.identity)

    def test_unassigned_planning_retirement_advice_is_review_not_impossible_submission(self):
        self.historical_proposed_planner()
        self.reconcile(base_id="5" * 40)
        before = deepcopy(self.state)
        advice = self.coordination()
        self.assertIn({"task_id": "planner", "operation": "review-retirement"}, advice["next_actions"])
        self.assertNotIn({"task_id": "planner", "operation": "submit-plan"}, advice["next_actions"])
        self.assertEqual(self.state, before)

    def test_unassigned_planning_retirement_preserves_historical_output_and_budget(self):
        self.historical_proposed_planner()
        self.reconcile(base_id="5" * 40)
        before = deepcopy(self.state)
        self.reject("accept", task_id="planner", base_id="5" * 40, **evidence())
        request = self.request("retire", task_id="planner", **evidence())
        result = self.apply_request(request)
        retired = self.state["tasks"]["planner"]
        expected = deepcopy(before)
        expected["revision"] += 1
        expected["tasks"]["planner"].update(state="retired", result={
            **evidence(), "output_sha256": before["tasks"]["planner"]["result"]["evidence_sha256"]})
        expected["receipts"].append(self.state["receipts"][-1])
        self.assertEqual(queue.encoded(self.state), queue.encoded(expected))
        self.assertEqual(self.coordination()["counts"]["decide"], 0)
        self.assertFalse(queue._records(self.state, "assign-planner"))
        self.assertFalse(queue._records(self.state, "submit-plan"))
        self.assertEqual(retired["attempts"], before["tasks"]["planner"]["attempts"])
        replay = self.apply_request(request, expected=before["revision"])
        self.assertEqual(replay, {**result, "replayed": True, "dispatch_allowed": False})
        self.assertEqual(queue.encoded(self.state), queue.encoded(expected))

    def test_assigned_planning_retirement_requires_actual_submission_and_reject_or_correct(self):
        for decision in ("reject", "correct"):
            with self.subTest(decision=decision):
                self.setUp()
                self.put(task_spec("planner", kind="planning", attempt_limit=1))
                self.reconcile()
                self.assign()
                self.propose("planner")
                self.reject("retire", task_id="planner", **evidence())
                proposal = self.submit(contract("code-a"))
                self.reject("retire", task_id="planner", **evidence())
                self.apply("decide-plan", proposal_id=proposal["request_id"], decision=decision, **evidence())
                self.reconcile(base_id="5" * 40)
                before = deepcopy(self.state)
                self.apply("retire", task_id="planner", **evidence())
                self.assertEqual(self.state["tasks"]["planner"]["attempts"], before["tasks"]["planner"]["attempts"])
                self.assertEqual(self.state["receipts"][:-1], before["receipts"])
                self.assertNotIn("code-a", self.state["tasks"])
                self.assertEqual(self.coordination()["counts"]["decide"], 0)
                self.assertEqual(queue._active_planning_areas(self.state), set())
                self.assertNotIn("accepted", [r["result"]["status"] for r in self.state["receipts"]])
                # The area is reusable, but retirement supplies no dependency credit.
                self.put(task_spec("next", kind="planning", base_id="5" * 40),
                         task_spec("dependent", depends_on=["planner"], base_id="5" * 40))
                self.assign("next")
                self.assertNotIn("dependent", self.summary()["ready_ids"])
                self.reject("claim", task_id="dependent", worker_id=None)

    def test_planning_retirement_refuses_any_older_undecided_submission(self):
        self.initialize()
        self.assign()
        self.propose("planner")
        old = self.submit(contract("old-code"))
        self.apply("retry", task_id="planner", reason_ref="evidence/new-attempt")
        self.reconcile()
        self.propose("planner", "new-worker")
        current = self.submit(contract("new-code"))
        self.apply("decide-plan", proposal_id=current["request_id"], decision="reject", **evidence())
        self.assertIn(old["request_id"], self.summary()["orchestration"]["pending_proposal_ids"])
        self.reject("retire", task_id="planner", **evidence())

    def test_planning_retirement_validation_requires_assignment_decision_history(self):
        self.initialize()
        self.assign()
        self.propose("planner")
        proposal = self.submit(contract("code-a"))
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="reject", **evidence())
        self.apply("retire", task_id="planner", **evidence())
        for missing in ("decide-plan", "submit-plan"):
            invalid = deepcopy(self.state)
            invalid["receipts"] = [r for r in invalid["receipts"] if r["result"].get("operation") != missing]
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                queue.validate(invalid, self.identity)
        invalid = deepcopy(self.state)
        queue._records(invalid, "decide-plan")[0]["result"]["payload"]["decision"] = "accept"
        with self.assertRaises(ValueError):
            queue.validate(invalid, self.identity)

    def test_planning_retirement_preserves_carried_actions(self):
        self.initialize()
        self.assign()
        self.propose("planner")
        request = self.request("submit-plan", task_id="planner",
                               token=self.state["tasks"]["planner"]["attempts"][-1]["id"],
                               contracts=[], blockers=[action("input-blocker", "dependency")])
        self.apply_request(request)
        first = queue._records(self.state, "open-cycle")[-1]["request_id"]
        carried = [action("accept:planner", "acceptance_overdue"),
                   action("proposal:" + request["request_id"], "acceptance_overdue"),
                   action("correction", "correction_required"), action("input-blocker", "dependency")]
        self.reconcile(resources_ready=False)
        self.close_cycle(first, [action(cause="orchestration_failure"), *carried])
        self.apply("decide-plan", proposal_id=request["request_id"], decision="correct", **evidence())
        self.apply("retire", task_id="planner", **evidence())
        cycle = self.open_cycle(areas=[])
        self.reconcile(resources_ready=False)
        for removed in carried:
            with self.subTest(removed=removed["id"]), self.assertRaises(ValueError):
                self.close_cycle(cycle, [action(cause="orchestration_failure"),
                                        *(item for item in carried if item != removed)])
        self.close_cycle(cycle, [action(cause="orchestration_failure")],
                         resolved=[{"id": item["id"], **evidence()} for item in carried])
        self.assertEqual(self.summary()["orchestration"]["progress"]["counts"]["complete"], 0)

    def test_planning_retirement_leaves_unrelated_pending_plans_visible(self):
        self.put(task_spec("planner", kind="planning"), task_spec("other", kind="planning"))
        self.open_cycle(areas=["area-a", "area-b"])
        self.assign()
        self.assign("other", "area-b")
        self.reconcile()
        self.propose("planner", "worker-a")
        self.propose("other", "worker-b")
        proposal = self.submit(contract("code-a"))
        other = self.request("submit-plan", task_id="other",
                             token=self.state["tasks"]["other"]["attempts"][-1]["id"],
                             contracts=[contract("code-b")], blockers=[])
        self.apply_request(other)
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="reject", **evidence())
        before = deepcopy(self.state)
        self.apply("retire", task_id="planner", **evidence())
        self.assertEqual(self.state["tasks"]["other"], before["tasks"]["other"])
        self.assertEqual(self.state["receipts"][:-1], before["receipts"])
        self.assertEqual(self.summary()["orchestration"]["pending_proposal_ids"], [other["request_id"]])
        self.assertEqual(queue._active_planning_areas(self.state), {"area-b"})
        self.assertEqual(self.coordination()["counts"]["decide"], 2)

    def test_accepted_planning_is_ineligible_for_retirement_after_decision(self):
        self.initialize()
        self.assign()
        self.propose("planner")
        proposal = self.submit(contract("code-a"))
        self.accept("planner")
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="reject", **evidence())
        self.reject("retire", task_id="planner", **evidence())

    def test_retirement_keeps_historical_action_until_explicit_evidenced_resolution(self):
        self.put(task_spec("obsolete"))
        cycle = self.open_cycle(areas=[])
        self.reconcile()
        self.propose("obsolete")
        self.close_cycle(cycle, [action(cause="scope_review"),
                                 action("accept:obsolete", "acceptance_overdue")])
        prior_close = deepcopy(queue._records(self.state, "close-cycle")[-1])
        cycle = self.open_cycle(areas=[])
        self.reconcile()
        self.apply("retire", task_id="obsolete", **evidence())
        self.assertEqual(self.coordination()["counts"]["decide"], 0)
        with self.assertRaisesRegex(ValueError, "unfinished actions were lost"):
            self.close_cycle(cycle, [action(cause="scope_review")])
        with self.assertRaises(ValueError):
            self.close_cycle(cycle, [action(cause="scope_review")],
                             resolved=[{"id": "accept:obsolete"}])
        _, result = self.close_cycle(cycle, [action(cause="scope_review")],
                                     resolved=[{"id": "accept:obsolete", **evidence()}])
        self.assertEqual(result["evidence"]["pending_acceptance"], [])
        self.assertEqual(result["evidence"]["accepted_tasks"], [])
        self.assertEqual(result["evidence"]["dispatch_bindings"], [])
        self.assertEqual(queue._records(self.state, "close-cycle")[0], prior_close)

    def test_planning_has_last_free_slot_without_preempting_running_work(self):
        self.initialize()
        self.put(task_spec("code", priority=100))
        self.assign()
        self.reconcile(limit_total=2)
        self.assertEqual(self.summary()["dispatchable_all_ids"], ["planner"])
        self.reject("claim", task_id="code", worker_id=None)
        claim = self.apply("claim", task_id="planner", worker_id=None)
        self.apply("bind", task_id="planner", token=claim["token"], worker_id="planner-worker")
        self.assertEqual(self.state["tasks"]["planner"]["state"], "running")

    def test_area_and_batch_bounds_duplicate_delivery_and_correction(self):
        self.initialize()
        self.put(task_spec("planner-two", kind="planning"))
        self.assign()
        self.reject("assign-planner", task_id="planner-two", area_id="area-a", unit_ids=["unit-a"], **evidence())
        self.propose("planner")
        with self.assertRaises(ValueError):
            self.submit(*(contract("code-" + str(i)) for i in range(4)))
        proposal = self.submit(contract("code-a"))
        before = deepcopy(self.state)
        self.apply_request(proposal, expected=self.state["revision"] - 1)
        self.assertEqual(self.state, before)
        with self.assertRaises(ValueError):
            self.submit(contract("code-a"))
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="correct", **evidence())
        self.assertNotIn("code-a", self.state["tasks"])

    def test_actions_and_stable_progress_survive_cycles_and_pause(self):
        self.put()
        cycle = self.open_cycle(areas=[])
        self.reconcile(resources_ready=False)
        first, _ = self.close_cycle(cycle, [action(cause="scope_review")])
        cycle = self.open_cycle(areas=[])
        self.reconcile(resources_ready=False)
        with self.assertRaises(ValueError):
            self.close_cycle(cycle, [])
        self.close_cycle(cycle, [action(cause="scope_review")], [unit("partial")])
        self.assertEqual(self.summary()["orchestration"]["progress"]["delta"]["partial"], 1)
        self.now += 61
        self.assertIsNone(self.summary()["counts"]["ready_coding"])
        self.assertEqual(self.summary()["orchestration"]["outstanding_actions"][0]["id"], "refill")
        request = self.request("open-cycle", trigger="resume", heartbeat_token=None,
                               backlog_ref="plan/backlog", backlog_sha256="c" * 64, eligible_areas=[],
                               unit_catalog=[{"id": "unit-a", "definition_sha256": "b" * 64}])
        with self.assertRaises(ValueError):
            queue.apply(self.state, request, expected_revision=self.state["revision"], identity=self.identity,
                        epoch=self.epoch, generation=self.generation, now=self.now, active=False)

    def test_held_planner_is_not_replenishment_underway(self):
        self.put(task_spec("planner", kind="planning", hold="missing-input"))
        cycle = self.open_cycle()
        self.assign()
        self.reconcile()
        with self.assertRaisesRegex(ValueError, "refill planning is absent"):
            self.close_cycle(cycle, [action()])

    def start_planning(self, count=1, *, area_count=4, serial=False):
        areas = [f"area-{index}" for index in range(area_count)]
        self.put(*(task_spec(f"planner-{index}", kind="planning", write_keys=
                            ["dispatch:serial"] if serial else []) for index in range(count)))
        cycle = self.open_cycle(areas=areas)
        self.reconcile()
        workers = []
        for index in range(count):
            task_id = f"planner-{index}"
            self.assign(task_id, areas[index])
            claim = self.apply("claim", task_id=task_id, worker_id=None)
            worker_id = f"worker-{index}"
            self.apply("bind", task_id=task_id, token=claim["token"], worker_id=worker_id)
            workers.append({"id": worker_id, "state": "active"})
            self.reconcile(workers)
        return cycle, workers

    def coordination(self):
        return queue.coordination_status(self.state, identity=self.identity, epoch=self.epoch,
                                         generation=self.generation, now=self.now)

    def test_failed_cycle_retains_idle_planning_debt_and_same_fingerprint(self):
        cycle, _ = self.start_planning()
        before = self.coordination()
        self.assertEqual(before["counts"]["plan"], 3)
        _, result = self.close_cycle(cycle, [action(cause="orchestration_failure")])
        self.assertTrue(result["evidence"]["failed"])
        self.assertEqual(self.coordination(), before)
        self.assertTrue(self.summary()["orchestration"]["orchestration_failed"])

    def test_coordination_preserves_finite_full_serial_resource_storage_native_limits(self):
        for boundary in ("finite", "full", "serial", "resources", "storage", "native", "stale"):
            with self.subTest(boundary=boundary):
                self.setUp()
                _, workers = self.start_planning(4 if boundary == "full" else 1,
                                                area_count=1 if boundary == "finite" else 6,
                                                serial=boundary == "serial")
                if boundary == "resources":
                    self.reconcile(workers, resources_ready=False)
                elif boundary == "native":
                    self.reconcile(workers, limit_total=2)
                elif boundary == "stale":
                    self.now += 61
                limit = len(queue.encoded(self.state)) + queue.CLEANUP_BYTES + queue.CLAIM_BYTES - 1
                with patch.object(queue, "MAX_BYTES", limit if boundary == "storage" else queue.MAX_BYTES):
                    self.assertEqual(self.coordination()["counts"]["plan"], 0)
                if boundary == "stale":
                    self.assertEqual(self.coordination()["counts"]["reconcile"], 1)

    def test_lead_owned_blockers_keep_spare_planning_capacity_actionable(self):
        cycle, _ = self.start_planning()
        blockers = [action(f"plan:area-{index}", "dependency") for index in range(1, 4)]
        self.close_cycle(cycle, [action(), *blockers])
        self.assertEqual(self.coordination()["counts"]["plan"], 3)

    def test_lead_owned_blockers_offer_useful_preparation_without_clearing_holds(self):
        cycle, _ = self.start_planning()
        blockers = [action(f"plan:area-{index}", "dependency") for index in range(1, 4)]
        blockers[-1]["owner"] = "external-custodian"
        self.close_cycle(cycle, [action(), *blockers])
        before = deepcopy(self.state)
        debt = self.coordination()
        self.assertEqual(debt["counts"]["plan"], 2)
        for area in ("area-1", "area-2"):
            self.assertIn({"task_id": area, "operation": "prepare-unblock-plan"}, debt["next_actions"])
        self.assertNotIn({"task_id": "area-3", "operation": "prepare-unblock-plan"}, debt["next_actions"])
        self.assertEqual(debt["counts"]["unblock"], 3)
        self.assertEqual(self.state, before)

    def test_blocker_preparation_preserves_pool_and_admission_limits(self):
        for boundary in ("normal", "full", "serial", "resources", "storage", "native", "stale"):
            with self.subTest(boundary=boundary):
                self.setUp()
                count = 4 if boundary == "full" else 1
                cycle, workers = self.start_planning(count, area_count=6, serial=boundary == "serial")
                self.close_cycle(cycle, [action(), *[
                    action(f"plan:area-{index}", "dependency") for index in range(count, 6)]])
                if boundary == "resources":
                    self.reconcile(workers, resources_ready=False)
                elif boundary == "native":
                    self.reconcile(workers, limit_total=2)
                elif boundary == "stale":
                    self.now += 61
                limit = len(queue.encoded(self.state)) + queue.CLEANUP_BYTES + queue.CLAIM_BYTES - 1
                before = deepcopy(self.state)
                with patch.object(queue, "MAX_BYTES", limit if boundary == "storage" else queue.MAX_BYTES):
                    debt = self.coordination()
                self.assertEqual(debt["counts"]["plan"], 3 if boundary == "normal" else 0)
                self.assertEqual(self.state, before)

    def test_carried_blocker_only_areas_remain_visible_unblock_debt(self):
        cycle, _ = self.start_planning()
        blockers = [action(f"plan:area-{index}", "dependency") for index in range(1, 4)]
        self.close_cycle(cycle, [action(), *blockers])
        before = deepcopy(self.state)
        debt = self.coordination()
        self.assertEqual(debt["counts"]["plan"], 3)
        self.assertEqual(debt["counts"].get("unblock", 0), 3)
        for index in range(1, 4):
            self.assertIn({"task_id": f"plan:area-{index}", "operation": "revisit-blocker"}, debt["next_actions"])
            self.assertIn({"task_id": f"area-{index}", "operation": "prepare-unblock-plan"}, debt["next_actions"])
        self.assertEqual(self.state, before)

    def test_every_accepted_area_blocker_cause_remains_unblock_debt(self):
        for cause in ("dependency", "acceptance_overdue", "correction_required", "unknown", "orchestration_failure"):
            with self.subTest(cause=cause):
                self.setUp()
                cycle, workers = self.start_planning(area_count=2)
                self.close_cycle(cycle, [action(), action("plan:area-1", cause)])
                before = deepcopy(self.state)
                debt = self.coordination()
                self.assertEqual(debt["counts"]["unblock"], 1)
                self.assertEqual(debt["counts"]["plan"], 1)
                self.assertEqual(debt["next_actions"], [
                    {"task_id": "area-1", "operation": "prepare-unblock-plan"},
                    {"task_id": "plan:area-1", "operation": "revisit-blocker"}])
                self.assertEqual(self.state, before)
                self.reconcile(workers)
                self.assertEqual(self.coordination(), debt)

    def test_carried_blockers_exclude_active_and_pending_undecided_planning(self):
        cycle, workers = self.start_planning(area_count=2)
        self.close_cycle(cycle, [action(), action("plan:area-0", "dependency"),
                                 action("plan:area-1", "dependency")])
        self.assertEqual(self.coordination()["counts"]["unblock"], 1)
        token = self.state["tasks"]["planner-0"]["attempts"][-1]["id"]
        self.reconcile([{**workers[0], "state": "quiescent"}])
        self.apply("settle", task_id="planner-0", token=token, outcome="proposed",
                   evidence_ref="evidence/result", evidence_sha256="a" * 64,
                   quiescence_ref="evidence/joined", unlaunched=False)
        request = self.request("submit-plan", task_id="planner-0", token=token,
                               contracts=[contract("code-a")], blockers=[])
        self.apply_request(request)
        self.accept("planner-0")
        debt = self.coordination()
        self.assertEqual(debt["counts"]["unblock"], 1)
        self.assertEqual(debt["counts"]["plan"], 1)
        self.assertIn({"task_id": "planner-0", "operation": "decide-plan"}, debt["next_actions"])
        self.assertNotIn({"task_id": "plan:area-0", "operation": "revisit-blocker"}, debt["next_actions"])
        self.apply("decide-plan", proposal_id=request["request_id"], decision="accept", **evidence())
        self.assertEqual(self.coordination()["counts"]["unblock"], 2)

    def test_removed_and_explicitly_resolved_area_blockers_stop_advisory_debt(self):
        cycle, workers = self.start_planning()
        blockers = [action(f"plan:area-{index}", "dependency") for index in range(1, 4)]
        self.close_cycle(cycle, [action(), *blockers])
        historical = deepcopy(queue._records(self.state, "close-cycle")[-1])
        debt = self.coordination()
        self.reconcile(workers)
        self.assertEqual(self.coordination(), debt)
        cycle = self.open_cycle(areas=["area-0", "area-2", "area-3"])
        self.reconcile(workers)
        self.assertEqual(self.coordination()["counts"]["unblock"], 2)
        with self.assertRaisesRegex(ValueError, "unfinished actions were lost"):
            self.close_cycle(cycle, [action(), *blockers[1:]])
        self.close_cycle(cycle, [action(), *blockers[1:]], resolved=[{"id": "plan:area-1", **evidence()}])
        self.open_cycle(areas=[f"area-{index}" for index in range(4)])
        debt = self.coordination()
        self.assertEqual(debt["counts"]["unblock"], 2)
        self.assertEqual(debt["counts"]["plan"], 3)
        self.assertIn({"task_id": "area-1", "operation": "assign-planner"}, debt["next_actions"])
        self.assertNotIn({"task_id": "plan:area-1", "operation": "revisit-blocker"}, debt["next_actions"])
        self.assertEqual(queue._records(self.state, "close-cycle")[0], historical)

    def test_unblock_shares_eight_action_turn_with_new_old_results_dispatch_and_planning(self):
        self.put(task_spec("a-old"), task_spec("z-new"),
                 *(task_spec(f"ready-{index}") for index in range(4)),
                 *(task_spec(f"held-{index}", hold="input") for index in range(12)))
        self.open_cycle(areas=["area-a", "area-b"])
        self.reconcile()
        self.propose("a-old", "old-worker")
        self.propose("z-new", "new-worker")
        before = deepcopy(self.state)
        debt = self.coordination()
        self.assertEqual(len(debt["next_actions"]), 8)
        self.assertEqual(debt["counts"]["unblock"], 12)
        self.assertEqual(debt["next_actions"][0], {"task_id": "z-new", "operation": "accept"})
        self.assertIn({"task_id": "a-old", "operation": "accept"}, debt["next_actions"])
        self.assertEqual({item["operation"] for item in debt["next_actions"]},
                         {"accept", "claim", "assign-planner", "revisit-blocker"})
        self.assertEqual(self.state, before)

    def test_accepted_planner_with_pending_decision_is_processed_before_replanning(self):
        self.initialize()
        self.open_cycle()
        self.assign()
        self.propose("planner")
        self.submit(contract("code-a"))
        self.accept("planner")
        debt = self.coordination()
        self.assertEqual(debt["counts"]["decide"], 1)
        self.assertEqual(debt["counts"]["plan"], 0)

    def test_one_of_four_planners_cannot_hide_unused_capacity(self):
        cycle, _ = self.start_planning()
        before = deepcopy(self.state)
        with self.assertRaisesRegex(ValueError, "eligible planning area left unexplained"):
            self.close_cycle(cycle, [action()])
        self.assertEqual(self.state, before)

    def test_uncovered_planning_areas_require_individual_blockers(self):
        cycle, _ = self.start_planning()
        blockers = [action(f"plan:area-{index}", "dependency") for index in range(1, 4)]
        with self.assertRaisesRegex(ValueError, "eligible planning area left unexplained"):
            self.close_cycle(cycle, [action(), *blockers[:2]])
        _, result = self.close_cycle(cycle, [action(), *blockers])
        self.assertFalse(result["evidence"]["failed"])

    def test_generic_or_false_underway_action_does_not_cover_an_area(self):
        for cause in ("planning_underway", "capacity", "resources", "storage", "backlog_exhausted"):
            with self.subTest(cause=cause):
                self.setUp()
                cycle, _ = self.start_planning()
                with self.assertRaisesRegex(ValueError, "eligible planning area left unexplained"):
                    self.close_cycle(cycle, [action(), *(action(f"plan:area-{i}", cause) for i in range(1, 4))])

    def test_four_planners_or_finite_backlog_need_no_filler(self):
        for count, area_count in ((4, 6), (2, 2), (1, 1)):
            with self.subTest(count=count, area_count=area_count):
                self.setUp()
                cycle, _ = self.start_planning(count, area_count=area_count)
                _, result = self.close_cycle(cycle, [action()])
                self.assertFalse(result["evidence"]["failed"])

    def test_real_global_admission_limits_do_not_require_extra_planners(self):
        for boundary in ("native", "resources", "unknown", "serial"):
            with self.subTest(boundary=boundary):
                self.setUp()
                cycle, workers = self.start_planning(serial=boundary == "serial")
                if boundary == "native":
                    self.reconcile(workers, limit_total=2)
                elif boundary == "resources":
                    self.reconcile(workers, resources_ready=False)
                elif boundary == "unknown":
                    self.reconcile(workers, native=False)
                _, result = self.close_cycle(cycle, [action()])
                self.assertFalse(result["evidence"]["failed"])

    def test_reusable_native_handle_is_available_planning_capacity(self):
        cycle, workers = self.start_planning()
        self.reconcile([*workers, {"id": "idle", "state": "quiescent"}], limit_total=3)
        with self.assertRaisesRegex(ValueError, "eligible planning area left unexplained"):
            self.close_cycle(cycle, [action()])

    def test_storage_pressure_keeps_cleanup_and_existing_planning(self):
        cycle, _ = self.start_planning()
        limit = len(queue.encoded(self.state)) + queue.CLEANUP_BYTES + queue.CLAIM_BYTES - 1
        with patch.object(queue, "MAX_BYTES", limit):
            self.assertEqual(self.summary()["storage"]["claim_slots"], 0)
            _, result = self.close_cycle(cycle, [action()])
            self.assertFalse(result["evidence"]["failed"])

    def test_old_acceptance_backlog_does_not_hide_idle_planning(self):
        cycle, workers = self.start_planning()
        self.put(task_spec("old-code"))
        claim = self.apply("claim", task_id="old-code", worker_id=None)
        self.apply("bind", task_id="old-code", token=claim["token"], worker_id="old-worker")
        self.reconcile([*workers, {"id": "old-worker", "state": "quiescent"}])
        self.apply("settle", task_id="old-code", token=claim["token"], outcome="proposed",
                   quiescence_ref="evidence/joined", unlaunched=False, **evidence())
        with self.assertRaisesRegex(ValueError, "eligible planning area left unexplained"):
            self.close_cycle(cycle, [action(cause="acceptance_overdue"),
                                     action("accept:old-code", "acceptance_overdue")])

    def test_old_acceptance_debt_does_not_mask_dispatch_or_useful_planning(self):
        self.start_planning()
        self.put(task_spec("old-code"), task_spec("independent-code"))
        claim = self.apply("claim", task_id="old-code", worker_id=None)
        self.apply("bind", task_id="old-code", token=claim["token"], worker_id="old-worker")
        workers = [{"id": "worker-0", "state": "active"}, {"id": "old-worker", "state": "quiescent"}]
        self.reconcile(workers)
        self.apply("settle", task_id="old-code", token=claim["token"], outcome="proposed",
                   quiescence_ref="evidence/joined", unlaunched=False, **evidence())
        before = self.coordination()
        self.assertEqual(before["counts"], {"reconcile": 0, "settle": 0, "decide": 1, "dispatch": 1, "plan": 3,
                                           "unblock": 0, "lead": 0})
        self.reconcile(workers)
        self.assertEqual(self.coordination(), before)
        self.apply("claim", task_id="independent-code", worker_id=None)
        debt = self.coordination()["counts"]
        self.assertEqual(debt["decide"], 1)
        self.assertEqual(debt["plan"], 3)
        self.assertEqual(self.state["tasks"]["old-code"]["state"], "proposed")

    def test_explicit_orchestration_failure_remains_recordable(self):
        cycle, _ = self.start_planning()
        _, result = self.close_cycle(cycle, [action(cause="orchestration_failure")])
        self.assertTrue(result["evidence"]["failed"])

    def test_first_report_cannot_drop_frozen_acceptance_inventory(self):
        self.put()
        cycle = self.open_cycle(areas=[])
        self.reconcile(resources_ready=False)
        with self.assertRaisesRegex(ValueError, "acceptance scope changed"):
            self.close_cycle(cycle, [action(cause="scope_review")], units=[])

    def test_blocker_only_result_survives_rejection_until_explicit_resolution(self):
        self.initialize()
        cycle = self.open_cycle()
        self.assign()
        self.propose("planner")
        request = self.request("submit-plan", task_id="planner", token=self.state["tasks"]["planner"]["attempts"][-1]["id"],
                               contracts=[], blockers=[action("input-blocker", "dependency")])
        self.apply_request(request)
        self.apply("decide-plan", proposal_id=request["request_id"], decision="reject", **evidence())
        with self.assertRaisesRegex(ValueError, "unfinished actions were lost"):
            self.close_cycle(cycle, [action(cause="orchestration_failure")])
        _, result = self.close_cycle(cycle, [action(cause="orchestration_failure"), action("input-blocker", "dependency")])
        self.assertEqual(result["evidence"]["pending_acceptance"], [])
        cycle = self.open_cycle(areas=[])
        self.reconcile(resources_ready=False)
        self.close_cycle(cycle, [action(cause="orchestration_failure")],
                         resolved=[{"id": "input-blocker", **evidence()}])

    def test_maximum_task_identity_has_representable_acceptance_obligation(self):
        identifier = "x" * 80
        self.put(task_spec(identifier))
        cycle = self.open_cycle(areas=[])
        self.reconcile()
        self.propose(identifier)
        self.close_cycle(cycle, [action(cause="acceptance_overdue"), action("accept:" + identifier, "acceptance_overdue")])

    def test_stale_close_can_be_replaced_for_same_pending_token(self):
        self.put()
        token = "9" * 32
        cycle = self.open_cycle(token, areas=[])
        self.reconcile(resources_ready=False)
        first, _ = self.close_cycle(cycle, [action(cause="scope_review")])
        self.reconcile(resources_ready=False)
        with self.assertRaises(ValueError):
            queue.cycle_for_ack(self.state, self.identity, self.epoch, self.generation, token, first["request_id"])
        cycle = self.open_cycle(token, areas=[])
        self.reconcile(resources_ready=False)
        second, _ = self.close_cycle(cycle, [action(cause="scope_review")])
        queue.cycle_for_ack(self.state, self.identity, self.epoch, self.generation, token, second["request_id"])

    def test_retry_and_reassignment_cannot_overlap_planning_area(self):
        self.initialize()
        self.assign()
        self.propose("planner")
        proposal = self.submit(contract("code-a"))
        self.apply("decide-plan", proposal_id=proposal["request_id"], decision="correct", **evidence())
        saved = deepcopy(self.state)
        self.apply("retry", task_id="planner", reason_ref="evidence/correction")
        self.put(task_spec("planner-two", kind="planning"))
        self.reject("assign-planner", task_id="planner-two", area_id="area-a", unit_ids=["unit-a"], **evidence())
        self.state = saved
        self.put(task_spec("planner-two", kind="planning"))
        self.assign("planner-two")
        self.reject("retry", task_id="planner", reason_ref="evidence/correction")


if __name__ == "__main__":
    unittest.main()
