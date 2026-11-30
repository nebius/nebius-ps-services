"""Prospective admitted bytes in isolated Git; native exits are explicit fixtures."""

import copy
from dataclasses import fields
import os
from pathlib import Path
import re
import signal
import tempfile
import time
import unittest
from unittest import mock

import test_workflow_test_revision as revision_fixtures
from test_workflow_execution import capacity_fixture, git
from test_workflow_fixture import complete_wave, replan_future, seed_validation
from test_workflow_task_acceptance import criterion
import workflow_candidate_preservation as owner
import workflow_execution as engine
import workflow_task_acceptance as acceptance
import workflow_validation as validation
from workflow_objectives import session_hash
from workflow_state import WorkflowError, digest, read, write


class ContractTests(unittest.TestCase):
    def test_every_copied_object_and_proof_record_is_screened(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            git(root, "init", "-b", "main")
            git(root, "config", "user.name", "Fixture")
            git(root, "config", "user.email", "fixture@example.invalid")
            path = root / "fixture-tree-marker.txt"
            path.write_text("fixture-before-marker\n")
            git(root, "add", path.name)
            git(root, "commit", "-m", "fixture-base-commit-marker")
            base = git(root, "rev-parse", "HEAD")
            path.write_text("fixture-after-marker\n")
            git(root, "add", path.name)
            git(root, "commit", "-m", "fixture-result-commit-marker")
            head = git(root, "rev-parse", "HEAD")
            for marker in ("fixture-base-commit-marker", "fixture-result-commit-marker",
                           "fixture-tree-marker", "fixture-before-marker", "fixture-after-marker"):
                with self.subTest(marker=marker), mock.patch(
                        "workflow_security.contains_sensitive", side_effect=lambda text: marker in text):
                    with self.assertRaises(owner.Ineligible):
                        owner._objects(root, base, head)
            record = root / "proof.json"
            record.write_text('{"reason": "fixture-record-marker"}')
            records = {}
            with mock.patch("workflow_security.contains_sensitive", return_value=True):
                with self.assertRaises(owner.Ineligible):
                    owner._record(root, record, records)
            self.assertEqual(records, {})

    def test_working_path_observation_preserves_exact_index_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            git(root, "init", "-b", "main")
            git(root, "config", "user.name", "Fixture")
            git(root, "config", "user.email", "fixture@example.invalid")
            git(root, "config", "diff.autoRefreshIndex", "true")
            path = root / "source.txt"
            path.write_bytes(b"original\n")
            (root / ".gitattributes").write_text("source.txt diff=fixture\n")
            git(root, "config", "diff.fixture.textconv", "false")
            git(root, "add", "source.txt", ".gitattributes")
            git(root, "commit", "-m", "fixture baseline")
            index = root / ".git/index"
            original = index.read_bytes()
            path.write_bytes(b"temporary\n")
            path.write_bytes(b"original\n")
            os.utime(path, (1000000000, 1000000000))
            self.assertEqual(engine._working_paths(root), [])
            self.assertEqual(index.read_bytes(), original)
            path.write_bytes(b"changed\n")
            self.assertEqual(engine._working_paths(root), ["source.txt"])
            self.assertEqual(index.read_bytes(), original)
            git(root, "add", "source.txt")
            staged = index.read_bytes()
            unusual = root / "new\tfile.txt"
            unusual.write_bytes(b"binary\0data")
            self.assertEqual(engine._working_paths(root), ["new\tfile.txt", "source.txt"])
            self.assertEqual(index.read_bytes(), staged)
            path.write_bytes(b"changed\0binary")
            path.chmod(0o755)
            self.assertEqual(engine._working_paths(root), ["new\tfile.txt", "source.txt"])
            self.assertEqual(index.read_bytes(), staged)

    def test_all_seventeen_task_fields_are_compared(self):
        from test_workflow_execution import PLAN
        old = engine._task_json(engine.parse_locked_plan(PLAN)[0])
        self.assertEqual(len(fields(engine.TaskPlan)), 17)
        new = {**copy.deepcopy(old), "task_id": "TASK-101", "position": old["position"] + 10}
        owner.compare_task(old, new, {})
        for field in fields(engine.TaskPlan):
            changed = copy.deepcopy(new)
            key = field.name
            changed[key] = {
                "task_id": old["task_id"], "position": old["position"], "dependencies": ["TASK-900"],
                "diagnosis_id": "diagnosis-1", "regression_oracle": {"changed": True},
                "ownership_complete": False,
            }.get(key, ["changed"] if isinstance(new[key], list) else "changed")
            with self.subTest(field=key), self.assertRaises(WorkflowError):
                owner.compare_task(old, changed, {})
        for key in old:
            with self.subTest(missing=key), self.assertRaises(WorkflowError):
                owner.compare_task({k: v for k, v in old.items() if k != key}, new, {})
        dependency = {**old, "dependencies": ["TASK-010"]}
        target = {**new, "dependencies": ["TASK-110"]}
        owner.compare_task(dependency, target, {"TASK-010": "TASK-110"})
        with self.assertRaises(WorkflowError):
            owner.compare_task(dependency, target, {"TASK-010": "TASK-120"})

    def test_packed_paths_objects_and_trees_reject_ambiguous_data(self):
        for path in (".", "..", "a/../b", "/a", ".git/config", "a\\b", "a//b", "a/"):
            with self.subTest(path=path), self.assertRaises(WorkflowError):
                owner._path(path)
        for tree in (b"100644 a\0", b"100644 ../a\0" + b"x" * 20,
                     (b"100644 a\0" + b"x" * 20) * 2):
            with self.assertRaises(WorkflowError):
                owner._tree(tree, "sha1")
        with self.assertRaises(WorkflowError):
            owner._oid("blob", b"x", "unknown")


class PreservationTests(revision_fixtures.ConcurrentTestRevisionFixture):
    second_target = True
    admit_second = True

    def configure_plan(self):
        super().configure_plan()
        self.fixture.plan.write_text(self.fixture.plan.read_text().replace(
            "- Write claims: exact: src/b.py", "- Write claims: exact: src/b.py; exact: src/c.py; exact: src/d.py"))
        seed_validation(self.fixture.plan)
        policy = read(acceptance.policy_path(self.fixture.plan))
        for task in engine.parse_locked_plan(self.fixture.plan.read_text()):
            code = "from pathlib import Path; assert Path('src/a.py').read_text() == 'RESULT = 1\\n'"
            if task.task_id == "TASK-002":
                code = ("from pathlib import Path; assert Path('src/b.py').read_text() == 'RESULT = 1\\n'; "
                        "assert not Path('src/c.py').exists(); assert Path('src/d.py').read_text() == 'RESULT = 1\\n'; "
                        "assert Path('src/d.py').stat().st_mode & 0o111")
            policy["tasks"][task.task_id]["criteria"] = [criterion(task.task_id + "-content", code=code)]
        write(acceptance.policy_path(self.fixture.plan), policy)
        original = self.fixture.result_write
        def result_write(assignment):
            original(assignment)
            if assignment["task_id"] == "TASK-002":
                (Path(assignment["worktree"]) / "src/c.py").unlink()
                added = Path(assignment["worktree"]) / "src/d.py"
                added.write_text("RESULT = 1\n")
                added.chmod(0o755)
        self.fixture.result_write = result_write
        original_prepare = self.fixture.prepare
        def prepare():
            result = original_prepare()
            integration = Path(result["integration_worktree"])
            (integration / "src").mkdir()
            (integration / "src/b.py").write_text("RESULT = 0\n")
            (integration / "src/c.py").write_text("obsolete = True\n")
            return result
        self.fixture.prepare = prepare

    def replacement(self, prepared):
        original = self.fixture.plan
        text = original.read_text()
        blocks = dict(re.findall(r"(?ms)^### (TASK-\d+)\n(.*?)(?=^### TASK-|\Z)", text))
        target = original.with_name("FEAT-001.plan.v2.md")
        target.write_text(text.replace("Plan v1", "Plan v2") + "".join(
            "### " + new + "\n" + blocks[old] for old, new in (("TASK-001", "TASK-003"), ("TASK-002", "TASK-004"))))
        target.with_suffix(".md.lock").write_text("locked\n")
        policy = copy.deepcopy(read(acceptance.policy_path(original)))
        mapping = {}
        for old, new in (("TASK-001", "TASK-003"), ("TASK-002", "TASK-004")):
            row = copy.deepcopy(policy["tasks"][old])
            for c in row["criteria"]:
                mapping[c["id"]] = new + "-" + c["id"]
                c["id"] = mapping[c["id"]]
            policy["tasks"][new] = row
        checks = copy.deepcopy(read(validation.plan_path(original)))
        checks["task_checks"].update({"TASK-003": copy.deepcopy(checks["task_checks"]["TASK-001"]),
                                     "TASK-004": copy.deepcopy(checks["task_checks"]["TASK-002"])})
        write(acceptance.policy_path(target), policy)
        write(validation.plan_path(target), checks)
        task = next(t for t in engine.parse_locked_plan(target.read_text()) if t.task_id == "TASK-004")
        member = {"donor": prepared["admitted_candidates"]["TASK-002"],
            "task_definition_sha256": engine.sha256_json(engine._task_json(task)), "dependency_map": {},
            "criterion_map": {"TASK-002-content": mapping["TASK-002-content"]}}
        sidecar = {"schema": owner.PLAN, "execution_id": "FEAT-001", "tasks": {"TASK-004": member},
                   "acceptance_sha256": digest(policy), "validation_sha256": digest(checks)}
        write(owner.plan_path(target), sidecar)
        target.write_text(target.read_text().replace("## Task Graph", "- " + owner.HEADER + ": " + digest(sidecar) + "\n\n## Task Graph"))
        return target

    def fresh(self):
        prepared = self.prepare_revision()
        self.assertEqual(set(prepared["admitted_candidates"]), {"TASK-002"})
        self.review(prepared)
        sealed = self.seal()
        target = self.replacement(prepared)
        replan_future(self.run_dir, "FEAT-001", target, None, session=self.session)
        write(self.run_dir / "host-capacity.json", capacity_fixture(self.run_dir, 8))
        assignments = engine.prepare_wave(self.run_dir, "FEAT-001", "WAVE-002")
        self.fresh_peer, self.fresh_donor = assignments
        self.assertEqual(self.fresh_donor["task_id"], "TASK-004")
        self.assertEqual(self.fresh_donor["base_head"], sealed["head"])
        return prepared, sealed, assignments

    def key(self, assignment):
        return self.run_dir, assignment["execution_id"], assignment["wave_id"], assignment["task_id"]

    def arm(self, assignment, native):
        return engine.arm_task(*self.key(assignment), assignment["assignment_digest"], next_session_sha256=session_hash(native))

    def start(self, assignment, native):
        return engine.start_task(*self.key(assignment), assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))

    def termination(self, assignment, native, suffix="exit"):
        path = self.run_dir / "execution/FEAT-001/terminations" / (native + "-" + suffix + ".json")
        write(path, {"schema": "workflow/worker-termination-v1", "assignment_digest": assignment["assignment_digest"],
            "worker_session_hash": session_hash(native), "observer_session_hash": session_hash(self.session),
            "status": "terminated", "native_handle": native,
            "observation": "Synthetic stopped native identity; real Git fixture only."})
        return path

    def finish(self, assignment, native):
        from workflow_worker_results import ingest_result
        produced = acceptance.produce(engine.assignment_path(*self.key(assignment)), native)
        self.assertEqual(produced["outcome"], "passed")
        termination = PreservationTests.termination(self, assignment, native)
        receipt = ingest_result(*self.key(assignment), self.fixture.result_payload(assignment), termination, self.session)
        result = engine.finish_task(*self.key(assignment), Path(receipt["receipt_path"]), "test: fresh acceptance",
                                   termination=termination, session_identity=self.session)
        engine.admit_task(*self.key(assignment), termination)
        return result, produced

    def kill_start(self, assignment, native, cut, *, requeue=None):
        """Kill only the forked fixture helper after its last owned subprocess.

        No native agent is launched. The parent later supplies a separately
        declared synthetic native-exit observation to the actual requeue owner.
        """
        child = os.fork()
        if child == 0:
            original_save, original_replace = owner._save, os.replace
            original_claim, original_write = engine._claim_worker_session, engine.write_json_atomic
            def stop():
                os.kill(os.getpid(), signal.SIGKILL)
            def save(path, value):
                result = original_save(path, value)
                if ((cut == "intent" and path.name == "intent.json")
                        or (cut == "materialized" and path.name == "materialized.json")
                        or (cut == "abort-intent" and path.name == "abort-requested.json")
                        or (cut == "aborted" and path.name == "aborted.json")):
                    stop()
                return result
            def replace(source, target, **kwargs):
                result = original_replace(source, target, **kwargs)
                if cut in {"first-file", "abort-first-file"} and Path(target) == Path(assignment["worktree"]) / "src/b.py":
                    stop()
                return result
            def claim(*args):
                result = original_claim(*args)
                if cut == "session-claim":
                    stop()
                return result
            def state(path, value, *args, **kwargs):
                if cut == "native-retired" and path == engine.task_path(*self.key(assignment)) and value.get("dispatched_at") is None:
                    stop()
                result = original_write(path, value, *args, **kwargs)
                if cut == "running" and path == engine.task_path(*self.key(assignment)) and value.get("status") == "running":
                    stop()
                return result
            try:
                with mock.patch.object(owner, "_save", save), mock.patch.object(os, "replace", replace), \
                     mock.patch.object(engine, "_claim_worker_session", claim), mock.patch.object(engine, "write_json_atomic", state):
                    if requeue is None:
                        self.start(assignment, native)
                    else:
                        self.requeue(assignment, requeue[0], native, termination=requeue[1])
            except BaseException:
                import traceback
                traceback.print_exc()
                os._exit(87)
            os._exit(88)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            result, status = os.waitpid(child, os.WNOHANG)
            if result:
                self.assertTrue(os.WIFSIGNALED(status), "fixture helper did not reach its declared death boundary")
                self.assertEqual(os.WTERMSIG(status), signal.SIGKILL)
                return
            time.sleep(0.05)
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)
        self.fail("owned fixture helper exceeded its bounded deadline")

    def requeue(self, assignment, armed, native, *, termination=None):
        return engine.requeue_task(*self.key(assignment), assignment["assignment_digest"], armed["dispatched_at"],
            confirmed_stopped=True, termination=termination or PreservationTests.termination(self, assignment, native))

    def test_native_death_at_each_prestart_boundary_aborts_before_ordinary_requeue(self):
        self.fresh()
        assignment = self.fresh_donor
        worker = Path(assignment["worktree"])
        for cut, abort_cut in zip(("intent", "first-file", "materialized", "session-claim"),
                                  ("abort-intent", "abort-first-file", "aborted", "native-retired")):
            with self.subTest(cut=cut):
                native = "preservation-cut-" + cut
                armed = self.arm(assignment, native)
                self.kill_start(assignment, native, cut)
                state = read(engine.task_path(*self.key(assignment)))
                self.assertEqual((state["status"], state["attempt"], state["worker_session_hash_history"]), ("assigned", 0, []))
                with self.assertRaisesRegex(engine.ExecutionError, "prestart abort"):
                    self.start(assignment, native)
                termination = PreservationTests.termination(self, assignment, native)
                self.kill_start(assignment, native, abort_cut, requeue=(armed, termination))
                result = self.requeue(assignment, armed, native, termination=termination)
                self.assertIsNone(result["dispatched_at"])
                self.assertEqual(result["attempt"], 0)
                self.assertEqual(git(worker, "status", "--porcelain", "--untracked-files=all"), "")
                directory = owner._operation(assignment, session_hash(native))
                self.assertTrue((directory / "aborted.json").exists())
                from workflow_native_launch import _path
                self.assertTrue(_path(self.run_dir, session_hash(native)).with_suffix(".retired.json").exists())
                if cut == "session-claim":
                    self.assertTrue((self.run_dir / "factory/sessions" / (session_hash(native) + ".json")).exists())
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.arm(assignment, native)
        native = "preservation-cut-running"
        armed = self.arm(assignment, native)
        self.kill_start(assignment, native, "running")
        state = read(engine.task_path(*self.key(assignment)))
        self.assertEqual((state["status"], state["attempt"]), ("running", 1))
        with self.assertRaisesRegex(engine.ExecutionError, "only an assigned"):
            self.requeue(assignment, armed, native)
        # Same-session replay can reconcile publication, never restore a running candidate.
        self.assertEqual(self.start(assignment, native), assignment)
        self.assertEqual((worker / "src/b.py").read_bytes(), b"RESULT = 1\n")

    def test_abort_rejects_unknown_bytes_index_head_and_wrong_native_proof(self):
        self.fresh()
        assignment, native = self.fresh_donor, "preservation-negative-abort"
        worker = Path(assignment["worktree"])
        armed = self.arm(assignment, native)
        stale = [engine.result_path(*self.key(assignment)),
                 acceptance._root(self.run_dir) / "tasks" / (acceptance._task_key(assignment, 1) + ".json"),
                 acceptance._root(self.run_dir) / "operations/prestart-adversarial.json"]
        for path in stale:
            write(path, {"status": "verified", "target": {"assignment_digest": assignment["assignment_digest"]}})
            try:
                with self.subTest(stale=path.parent.name), self.assertRaises(engine.ExecutionError):
                    self.start(assignment, native)
                self.assertFalse((owner._operation(assignment, session_hash(native)) / "intent.json").exists())
            finally:
                path.unlink()  # Remove only this fixture's deliberately inconsistent record.
        self.kill_start(assignment, native, "first-file")
        directory = owner._operation(assignment, session_hash(native))
        intent = read(directory / "intent.json")
        termination = PreservationTests.termination(self, assignment, native)
        correct = read(termination)
        write(termination, {**correct, "worker_session_hash": "a" * 64})
        with self.assertRaises(engine.ExecutionError):
            self.requeue(assignment, armed, native, termination=termination)
        self.assertFalse((directory / "abort-requested.json").exists())
        write(termination, correct)
        target = worker / "src/b.py"
        target.write_bytes(b"UNOWNED = 1\n")
        with self.assertRaisesRegex(engine.ExecutionError, "unowned candidate"):
            self.requeue(assignment, armed, native, termination=termination)
        self.assertEqual(target.read_bytes(), b"UNOWNED = 1\n")
        target.write_bytes(b"RESULT = 1\n")
        for name in [intent["index"], *intent["head_files"]]:
            path = Path(name)
            original = path.read_bytes()
            path.write_bytes(original + b"changed\n")
            try:
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.requeue(assignment, armed, native, termination=termination)
            finally:
                path.write_bytes(original)
        unknown = worker / "unknown.txt"
        unknown.write_bytes(b"keep\n")
        with self.assertRaisesRegex(engine.ExecutionError, "unowned candidate"):
            self.requeue(assignment, armed, native, termination=termination)
        self.assertEqual(unknown.read_bytes(), b"keep\n")
        unknown.unlink()  # Exact fixture-created adversarial input, never an owner cleanup.
        rogue = directory / "content/unknown"
        rogue.write_bytes(b"keep staging\n")
        with self.assertRaisesRegex(engine.ExecutionError, "unowned bytes"):
            self.requeue(assignment, armed, native, termination=termination)
        self.assertEqual(rogue.read_bytes(), b"keep staging\n")
        rogue.unlink()
        self.requeue(assignment, armed, native, termination=termination)
        self.assertEqual(git(worker, "status", "--porcelain", "--untracked-files=all"), "")

    def test_prospective_pack_sidecar_and_original_contract_fail_closed(self):
        prepared, _sealed, _assignments = self.fresh()
        assignment = self.fresh_donor
        reference = prepared["admitted_candidates"]["TASK-002"]
        pack, record, _objects, _closure = owner.history(self.run_dir, reference, retired=True)
        pack_path = self.run_dir / reference["path"]
        original_pack = pack_path.read_bytes()
        changed = {**pack, "lineage": [{"unsupported": "selected revision"}]}
        write(pack_path, changed)
        try:
            with self.assertRaisesRegex(WorkflowError, "first-generation original"):
                owner._unpack(self.run_dir, {**reference, "sha256": digest(changed)})
        finally:
            pack_path.write_bytes(original_pack)
        evidence = [self.run_dir / reference["path"], self.run_dir / pack["roles"]["produced"],
                    self.run_dir / pack["roles"]["native_reservation"]]
        archive = self.run_dir / "execution/FEAT-001/retired-workers" / record("assignment")["assignment_digest"]
        evidence += [archive / "snapshot.json", archive / "retired.json"]
        blob = pack["delta"]["src/b.py"]["after"]["oid"]
        evidence += [(self.run_dir / reference["path"]).parent / "objects" / blob]
        for path in evidence:
            original = path.read_bytes()
            path.write_bytes(original + b"changed")
            try:
                with self.subTest(path=path.name), self.assertRaises((WorkflowError, ValueError)):
                    owner.history(self.run_dir, reference, retired=True)
            finally:
                path.write_bytes(original)
        write(archive / "retained.json", {"unsupported": "protected disposition"})
        with self.assertRaises(WorkflowError):
            owner.history(self.run_dir, reference, retired=True)
        (archive / "retained.json").unlink()
        counterfeit = copy.deepcopy(assignment)
        counterfeit.pop("candidate_preservation")
        counterfeit["assignment_digest"] = engine.sha256_json({k: v for k, v in counterfeit.items() if k != "assignment_digest"})
        with self.assertRaises(WorkflowError):
            engine._validate_assignment_record(counterfeit)

        plan = Path(engine._load_coordinator(self.run_dir, "FEAT-001")["plan_path"])
        original_plan = plan.read_text()
        sidecar_path = owner.plan_path(plan)
        original_sidecar = read(sidecar_path)
        policy_path, validation_path = acceptance.policy_path(plan), validation.plan_path(plan)
        original_policy, original_validation = read(policy_path), read(validation_path)
        for change in ("check", "disposition", "validation", "rollback", "criterion-reuse", "duplicate-donor"):
            sidecar = copy.deepcopy(original_sidecar)
            policy, checks = copy.deepcopy(original_policy), copy.deepcopy(original_validation)
            text = original_plan
            row = policy["tasks"]["TASK-004"]["criteria"][0]
            if change == "check":
                row["check"]["definition"]["argv"][-1] = "pass"
            elif change == "disposition":
                row.update(disposition="not_applicable", check=None)
            elif change == "validation":
                checks["task_checks"]["TASK-004"][0]["argv"][-1] = "pass"
            elif change == "rollback":
                prefix, task = text.split("### TASK-004", 1)
                text = prefix + "### TASK-004" + task.replace("stop on contract drift", "ignore contract drift")
                parsed = next(t for t in engine.parse_locked_plan(text) if t.task_id == "TASK-004")
                sidecar["tasks"]["TASK-004"]["task_definition_sha256"] = engine.sha256_json(engine._task_json(parsed))
            elif change == "criterion-reuse":
                row["id"] = "TASK-002-content"
                sidecar["tasks"]["TASK-004"]["criterion_map"] = {"TASK-002-content": "TASK-002-content"}
            else:
                sidecar["tasks"]["TASK-003"] = copy.deepcopy(sidecar["tasks"]["TASK-004"])
                parsed = next(t for t in engine.parse_locked_plan(text) if t.task_id == "TASK-003")
                sidecar["tasks"]["TASK-003"]["task_definition_sha256"] = engine.sha256_json(engine._task_json(parsed))
            sidecar.update(acceptance_sha256=digest(policy), validation_sha256=digest(checks))
            text = text.replace(digest(original_sidecar), digest(sidecar))
            write(policy_path, policy)
            write(validation_path, checks)
            write(sidecar_path, sidecar)
            plan.write_text(text)
            try:
                with self.subTest(change=change), self.assertRaises(WorkflowError):
                    owner.verify_plan(self.run_dir, "FEAT-001", plan, engine.parse_locked_plan(text))
            finally:
                write(policy_path, original_policy)
                write(validation_path, original_validation)
                write(sidecar_path, original_sidecar)
                plan.write_text(original_plan)
        self.assertEqual(read(engine.task_path(*self.key(assignment)))["attempt"], 0)
        self.assertEqual((Path(assignment["worktree"]) / "src/b.py").read_bytes(), b"RESULT = 0\n")

    def test_old_acceptance_cannot_pass_a_failed_fresh_candidate(self):
        self.fresh()
        assignment, native = self.fresh_donor, "fresh-failed-preservation"
        self.arm(assignment, native)
        self.start(assignment, native)
        worker = Path(assignment["worktree"])
        (worker / "src/b.py").write_bytes(b"RESULT = 2\n")
        produced = acceptance.produce(engine.assignment_path(*self.key(assignment)), native)
        self.assertEqual(produced["outcome"], "failed")
        with self.assertRaises(WorkflowError):
            acceptance.verify_task(assignment, 1, acceptance.snapshot_tree(worker, assignment["base_head"]))
        self.assertFalse(engine.result_path(*self.key(assignment)).exists())
        self.assertEqual(read(engine.task_path(*self.key(assignment)))["attempt"], 1)

    def test_ineligible_capture_does_not_block_revision_or_allow_retrospective_donor(self):
        import workflow_task_claims as claims
        original = read(engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-002"))
        # Eligibility boundary only: these mocks do not qualify revised lineage.
        # The real selector must succeed before any unsupported donor is omitted.
        revised_path = self.run_dir / "execution/FEAT-001/helper-revisions" / ("a" * 64) / "assignment.json"
        with mock.patch.object(claims, "_assignment", return_value=original) as authenticate, \
             mock.patch.object(engine, "assignment_path", return_value=revised_path):
            self.assertEqual(owner.capture(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"],
                                           "WAVE-001", ["tests/contract.txt"]), {})
            authenticate.assert_called_once()
        with mock.patch.object(claims, "_assignment", return_value={**original, "candidate_preservation": {}}) as authenticate:
            self.assertEqual(owner.capture(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"],
                                           "WAVE-001", ["tests/contract.txt"]), {})
            authenticate.assert_called_once()
        with mock.patch.object(claims, "_assignment", side_effect=WorkflowError("CLAIMS_INVALID", "invalid lineage")), \
             mock.patch.object(engine, "assignment_path", return_value=revised_path), self.assertRaises(WorkflowError):
            owner.capture(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"], "WAVE-001", ["tests/contract.txt"])
        with mock.patch.object(owner, "_record", side_effect=owner.Ineligible("screened proof")):
            self.assertEqual(owner.capture(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"],
                                           "WAVE-001", ["tests/contract.txt"]), {})
        with mock.patch.object(owner, "_record", side_effect=WorkflowError("PROOF_INVALID", "invalid proof")), \
             self.assertRaises(WorkflowError):
            owner.capture(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"], "WAVE-001", ["tests/contract.txt"])
        with mock.patch.object(owner, "MAX_BYTES", 1):
            prepared = self.prepare_revision()
        self.assertNotIn("admitted_candidates", prepared)
        self.assertFalse((owner._root(self.run_dir, "FEAT-001") / "donors").exists())
        self.assertEqual(self.prepare_revision(), prepared)
        self.review(prepared)
        self.seal()
        self.assertEqual(read(engine.wave_path(self.run_dir, "FEAT-001", "WAVE-001"))["status"], "superseded")
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            owner.capture(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"], "WAVE-001", ["tests/contract.txt"])

    def test_exact_preserved_bytes_after_real_gc_need_fresh_acceptance_and_full_wave(self):
        old_assignment = read(engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-002"))
        old_result = read(engine.result_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-002"))
        historical = {path: path.read_bytes() for path in (self.run_dir / "execution/FEAT-001").glob("assignments/*/*.json")}
        prepared, sealed, assignments = self.fresh()
        reference = prepared["admitted_candidates"]["TASK-002"]
        pack, _record, _objects, _closure = owner.history(self.run_dir, reference, retired=True)
        self.assertFalse(Path(old_assignment["worktree"]).exists())
        self.assertFalse(engine.local_branch_exists(self.project, old_assignment["branch"]))
        # This removes actual donor-only objects, not merely its worktree or ref.
        git(self.project, "reflog", "expire", "--expire=now", "--all")
        git(self.project, "gc", "--prune=now")
        unreachable = [old_result["head"], old_result["tree"], pack["delta"]["src/b.py"]["after"]["oid"]]
        for identity in unreachable:
            self.assertNotEqual(engine._run(["git", "cat-file", "-e", identity], self.project,
                "prove donor-only Git object collection", check=False).returncode, 0)
        with mock.patch.object(engine, "git", side_effect=AssertionError("historical reader used live Git")):
            owner.history(self.run_dir, reference, retired=True)
        assignment = self.fresh_donor
        worker = Path(assignment["worktree"])
        self.assertEqual((worker / "src/b.py").read_bytes(), b"RESULT = 0\n")
        self.arm(assignment, "fresh-preserved-worker")
        self.start(assignment, "fresh-preserved-worker")
        for path in ("src/b.py", "src/d.py"):
            self.assertEqual((worker / path).read_bytes(), b"RESULT = 1\n")
        self.assertFalse((worker / "src/c.py").exists())
        self.assertTrue((worker / "src/d.py").stat().st_mode & 0o111)
        self.assertEqual(git(worker, "rev-parse", "HEAD"), sealed["head"])
        self.assertEqual(git(worker, "diff", "--cached", "--name-only"), "")
        state = read(engine.task_path(*self.key(assignment)))
        self.assertEqual(state["attempt"], 1)
        with self.assertRaises(WorkflowError):
            acceptance.verify_task(assignment, 1, acceptance.snapshot_tree(worker, assignment["base_head"]))
        result, _produced = self.finish(assignment, "fresh-preserved-worker")
        self.assertNotEqual(result["task_acceptance_receipt_sha256"], old_result["task_acceptance_receipt_sha256"])
        self.assertEqual(git(worker, "rev-parse", "HEAD^"), sealed["head"])
        with self.assertRaises(engine.ExecutionError):
            engine.integrate_wave(self.run_dir, "FEAT-001", "WAVE-002")
        peer = self.fresh_peer
        self.arm(peer, "fresh-independent-worker")
        self.start(peer, "fresh-independent-worker")
        self.fixture.result_write(peer)
        self.finish(peer, "fresh-independent-worker")
        engine.integrate_wave(self.run_dir, "FEAT-001", "WAVE-002")
        complete_wave(self.run_dir, "FEAT-001", "WAVE-002", "Fresh original full wave checks", session=self.session)
        self.assertEqual(historical, {path: path.read_bytes() for path in historical})


if __name__ == "__main__":
    unittest.main()
