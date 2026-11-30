"""Isolation authority controls; small tests replace Git/basis/native preflights.

The separate lifecycle case retains real Git and all canonical ancestry checks.
No test claims production/native concurrency qualification.
"""
from contextlib import ExitStack
from pathlib import Path
import sys
import hashlib
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest import mock

import workflow_candidate as candidate
import workflow_execution as engine
import workflow_objectives as objectives
import workflow_resources as resources
import workflow_task_acceptance as acceptance
import workflow_task_claims as claims
import workflow_validation as validation
import workflow_validation_isolation as owner
from workflow_state import WorkflowError, lock, read, write
import test_workflow_execution as fixtures


def review(subject):
    cwd = Path(subject["cwd"])
    tools = {str(Path(sys.executable).resolve()): owner._regular_hash(Path(sys.executable).resolve(), tool=True)}
    return {"schema": owner.SCHEMA, "subject": subject,
            "files": {"README.md": owner._regular_hash(cwd / "README.md")}, "tools": tools,
            "effects": {"reads": [str(cwd)], "writes": [], "network": "none",
                        "resources": [subject["resource"]] if subject["kind"] == "runtime" else [],
                        "external": "resource-owner" if subject["kind"] == "runtime" else "none", "shared_cache": False},
            "review": {"code_review": "passed", "security_review": "passed",
                       "findings": "Synthetic test checks only read their exact isolated source and declared resource."}}


class IsolationControls(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.run = self.home / "runs/project/run"
        self.run.mkdir(parents=True)
        self.patches = ExitStack()
        self.addCleanup(self.patches.close)
        self.coordinators, self.tasks = {}, {}
        for number in (1, 2):
            execution = f"FEAT-{number:03d}"
            cwd = self.home / execution
            cwd.mkdir()
            (cwd / "README.md").write_text("bounded source\n")
            plan = self.home / (execution + ".md")
            plan.write_text(fixtures.PLAN.split("### TASK-002")[0].replace("FEAT-001", execution)
                            .replace("src/a.py", f"src/{number}.py").replace("code:a", f"code:{number}"))
            self.coordinators[execution] = {"integration_worktree": str(cwd), "plan_path": str(plan),
                "git_root": str(self.home), "git_common_dir": str(self.home / "common"), "integration_branch": "branch-" + execution, "task_waves": {"TASK-001": "WAVE-001"}}
            self.tasks[(execution, "WAVE-001", "TASK-001")] = engine.parse_locked_plan(plan.read_text())[0]
        self.patches.enter_context(mock.patch.object(engine, "_load_coordinator", side_effect=lambda r, ex: self.coordinators[ex]))
        self.patches.enter_context(mock.patch.object(engine, "worktrees", side_effect=lambda *args: {Path(c["integration_worktree"]): {"branch": "refs/heads/" + c["integration_branch"]} for c in self.coordinators.values()}))
        self.patches.enter_context(mock.patch.object(engine, "git_common_dir", return_value=self.home / "common"))
        self.patches.enter_context(mock.patch.object(engine, "branch", side_effect=lambda cwd: self.coordinators[cwd.name]["integration_branch"]))
        self.patches.enter_context(mock.patch.object(engine, "_execution_transition_lock", side_effect=lambda *args: lock(self.run.parent)))
        self.patches.enter_context(mock.patch.object(objectives, "authorize_coordinator", side_effect=self.authenticate))
        self.patches.enter_context(mock.patch.object(claims, "inventory", return_value=({}, set(), set(), {})))
        self.check = {"id": "bounded", "argv": ["{python}", "-I", "-c", "pass"],
                      "execution_policy": {"observation_interval_seconds": 30, "deadline": None}, "environment_keys": []}
        self.plan = {"schema": validation.SCHEMA, "final_checks": [self.check], "wave_checks": [self.check], "task_checks": {"TASK-001": [self.check]}}
        self.patches.enter_context(mock.patch.object(validation, "load_plan", return_value=self.plan))
        self.identity = {"run_id": self.run.name, "execution_id": "FEAT-001", "wave_id": None, "task_id": None,
                         "basis_sha256": "a" * 64, "head": "b" * 40, "tree": "c" * 40, "inputs": {"waves": {}}}
        self.cwd = Path(self.coordinators["FEAT-001"]["integration_worktree"])
        self.patches.enter_context(mock.patch.object(candidate, "_target_identity", return_value=(self.identity, self.cwd)))
        self.subject = owner.validation_subject(self.run, "FEAT-001", target=self.identity, cwd=self.cwd, plan=self.plan)
        self.operation = validation.digest(self.identity)
        self.operation_path = validation._root(self.run, "FEAT-001") / "operations" / (self.operation + ".json")

    @staticmethod
    def authenticate(run, session):
        if session != "root":
            raise WorkflowError("OWNERSHIP_INVALID", "synthetic foreign root")
        return {"coordinator_session_sha256": objectives.session_hash(session)}, {}

    def admit(self, subject=None):
        subject = subject or self.subject
        with mock.patch.object(owner, "_canonical_subject", return_value=subject):
            return owner.admit_review(self.run, subject["execution_id"], review(subject), session="root")

    def reserve(self, *, publish=True):
        self.admit()
        intent = owner.reserve(self.run, self.identity, self.cwd, self.plan,
                               coordinator_sha=objectives.session_hash("root"))
        if publish:
            intent = {**intent, "status": "running"}
            write(self.operation_path, intent)
        return intent

    def peer(self, kind="acceptance"):
        cwd = self.coordinators["FEAT-002"]["integration_worktree"]
        target = {"execution_id": "FEAT-002", "wave_id": "WAVE-001", "task_id": "TASK-001", "tree": "d" * 40, "basis_sha256": "a" * 64}
        return {"kind": kind, "execution_id": "FEAT-002", "cwd": cwd, "branch": "branch-FEAT-002", "target": target}

    def test_review_auth_and_source_drift_deny_without_claim(self):
        with self.assertRaisesRegex(WorkflowError, "foreign root"):
            owner.admit_review(self.run, "FEAT-001", review(self.subject), session="other")
        self.admit()
        (self.cwd / "README.md").write_text("changed")
        with self.assertRaisesRegex(WorkflowError, "source or executable changed"):
            owner.reserve(self.run, self.identity, self.cwd, self.plan, coordinator_sha=objectives.session_hash("root"))
        self.assertEqual(owner._claims(self.run), [])

    def test_acceptance_scope_only_selects_original_implementation_checks(self):
        policy = {"criteria": [
            {"id": "implementation", "purpose": "implementation", "disposition": "check", "check": {"kind": "command", "definition": self.check}},
            {"id": "optional", "purpose": "uat", "disposition": "check", "check": {"kind": "container"}}]}
        assignment = {"execution_id": "FEAT-002", "worktree": self.coordinators["FEAT-002"]["integration_worktree"],
                      "branch": "branch-FEAT-002", "assignment_digest": "a" * 64}
        subject = owner.acceptance_subject(assignment, policy, self.peer()["target"])
        self.assertTrue(subject["supports_isolation"])
        self.assertEqual([c["id"] for c in subject["commands"]], [self.check["id"]])
        self.assertEqual(subject["checks_sha256"], owner.digest(policy))

    def test_network_shared_output_and_unsupported_runtime_reviews_deny(self):
        for key, value in (("network", "public"), ("shared_cache", True), ("writes", [str(self.home)])):
            changed = review(self.subject)
            changed["effects"][key] = value
            with self.subTest(key=key), self.assertRaises(WorkflowError):
                owner._validate_review(self.run, changed)
        subject = {**self.peer(), "supports_isolation": False}
        with self.assertRaisesRegex(WorkflowError, "global runtime"):
            owner._validate_review(self.run, review(subject))

    def test_orphan_claim_and_missing_claim_are_both_blocking(self):
        intent = self.reserve(publish=False)
        with self.assertRaisesRegex(WorkflowError, "not quiescent"):
            validation.require_quiescent(self.run)
        write(self.operation_path, intent)
        claim = owner._claims(self.run)[0]
        claim.unlink()
        with self.assertRaisesRegex(WorkflowError, "lost its claim"):
            owner.active_claims(self.run)

    def test_changed_operation_binding_and_false_cleanup_deny(self):
        intent = self.reserve()
        write(self.operation_path, {**intent, "authorization": {"mode": "global"}})
        with self.assertRaisesRegex(WorkflowError, "exact claim"):
            owner.active_claims(self.run)
        write(self.operation_path, {**intent, "status": "verified", "receipt": {"outcomes": [{"local_group_quiescent": False}]}})
        with self.assertRaisesRegex(WorkflowError, "cleanup"):
            owner.release(self.run, "FEAT-001", self.operation)
        self.assertFalse(owner._claims(self.run)[0].with_name("release.json").exists())

    def test_terminal_release_is_exact_idempotent_and_never_retry(self):
        intent = self.reserve()
        record = {**intent, "status": "interrupted", "termination_proven": True, "failure_code": "original"}
        write(self.operation_path, record)
        owner.release(self.run, "FEAT-001", self.operation)
        owner.release(self.run, "FEAT-001", self.operation)
        self.assertEqual(owner.active_claims(self.run), [])
        with self.assertRaisesRegex(WorkflowError, "prior validation claim"):
            owner.reserve(self.run, self.identity, self.cwd, self.plan, coordinator_sha=objectives.session_hash("root"))
        self.assertEqual(read(self.operation_path), record)

    def test_global_historical_operation_blocks_new_worker_and_effect(self):
        write(self.operation_path, {"status": "running", "target": self.identity})
        with self.assertRaisesRegex(WorkflowError, "global final"):
            owner.require_worker_compatible(self.run, ("FEAT-002", "WAVE-001", "TASK-001"), self.tasks[("FEAT-002", "WAVE-001", "TASK-001")])
        with self.assertRaisesRegex(WorkflowError, "unknown"):
            owner.effect_binding(self.run, self.peer())

    def test_nonoverlap_worker_admits_but_selected_and_logical_overlap_deny(self):
        self.reserve()
        key = ("FEAT-002", "WAVE-001", "TASK-001")
        owner.require_worker_compatible(self.run, key, self.tasks[key])
        with self.assertRaisesRegex(WorkflowError, "selected execution"):
            owner.require_worker_compatible(self.run, ("FEAT-001", "WAVE-001", "TASK-001"), self.tasks[("FEAT-001", "WAVE-001", "TASK-001")])
        with self.assertRaisesRegex(WorkflowError, "conflicts"):
            owner.require_worker_compatible(self.run, key, self.tasks[("FEAT-001", "WAVE-001", "TASK-001")])

    def test_late_direct_acceptance_denies_before_operation_or_index_then_disjoint_allows(self):
        self.reserve()
        subject = self.peer()
        index = acceptance._root(self.run) / "indices/held.json"
        with self.assertRaisesRegex(WorkflowError, "unknown"):
            acceptance._reserve(self.run, "trial", subject["target"], [index])
        self.assertFalse(index.exists())
        self.assertFalse((acceptance._root(self.run) / "operations/trial.json").exists())
        self.admit(subject)
        binding = owner.effect_binding(self.run, subject)
        acceptance._reserve(self.run, "trial", subject["target"], [index], effect_authorization=binding)
        record = read(acceptance._root(self.run) / "operations/trial.json")
        self.assertEqual(record["effect_authorization"], binding)
        self.assertEqual(read(index), {"operation": "trial"})

    def test_acceptance_first_requires_original_exact_scope(self):
        subject = self.peer()
        path = acceptance._root(self.run) / "operations/peer.json"
        write(path, {"status": "running", "target": subject["target"]})
        self.admit()
        with self.assertRaisesRegex(WorkflowError, "no frozen effect"):
            owner.reserve(self.run, self.identity, self.cwd, self.plan, coordinator_sha=objectives.session_hash("root"))
        self.assertEqual(owner._claims(self.run), [])
        self.admit(subject)
        binding = owner.effect_binding(self.run, subject)
        write(path, {"status": "running", "target": subject["target"], "effect_authorization": binding})
        with mock.patch.object(owner, "_canonical_subject", return_value=subject):
            owner.reserve(self.run, self.identity, self.cwd, self.plan, coordinator_sha=objectives.session_hash("root"))
        write(path, {"status": "running", "target": {**subject["target"], "tree": "f" * 40}, "effect_authorization": binding})
        with self.assertRaisesRegex(WorkflowError, "binding changed"):
            list(owner._peer_operations(self.run, "FEAT-001"))

    def test_ordinary_candidate_remains_global_despite_admitted_review(self):
        self.admit()
        import workflow_deferred_writers as writers
        with mock.patch.object(writers, "require_no_live_writers", side_effect=WorkflowError("WRITERS_ACTIVE", "peer")), self.assertRaises(Exception):
            candidate.target(self.run, "FEAT-001", self.coordinators["FEAT-001"])

    def test_shared_or_detached_actual_ref_denies_before_new_claim(self):
        self.admit()
        subject = self.peer()
        self.admit(subject)
        self.reserve()
        with mock.patch.object(engine, "branch", return_value="branch-FEAT-001"):
            with self.assertRaisesRegex(WorkflowError, "branch ownership"):
                owner.effect_binding(self.run, subject)
        self.coordinators["FEAT-002"]["integration_branch"] = "branch-FEAT-001"
        with self.assertRaisesRegex(WorkflowError, "mutable Git ref"):
            owner.require_worker_compatible(self.run, ("FEAT-002", "WAVE-001", "TASK-001"), self.tasks[("FEAT-002", "WAVE-001", "TASK-001")])


    def runtime_fixture(self):
        assignment = {"owner": "agentic-sdlc", "run_dir": str(self.run), "execution_id": "FEAT-002",
            "wave_id": "WAVE-001", "task_id": "TASK-001", "assignment_digest": "e" * 64,
            "basis_sha256": "a" * 64, "worktree": self.coordinators["FEAT-002"]["integration_worktree"],
            "base_head": "b" * 40, "branch": "branch-FEAT-002", "conflict_domains": ["runtime:private-peer"]}
        state = {"worker_session_hash": objectives.session_hash("worker"), "status": "running"}
        path = self.run / "assignment.json"
        self.patches.enter_context(mock.patch.object(resources, "historical_assignment", return_value=assignment))
        self.patches.enter_context(mock.patch.object(resources, "_identity", return_value=(assignment, state)))
        self.patches.enter_context(mock.patch.object(resources, "validate_run", return_value=({"coordinator_session_sha256": objectives.session_hash("root")}, {})))
        self.patches.enter_context(mock.patch.object(acceptance, "snapshot_tree", return_value="b" * 40))
        return assignment, state, path, "private-peer"

    def test_late_runtime_acquire_and_consume_deny_before_access(self):
        assignment, state, path, resource = self.runtime_fixture()
        self.reserve()
        with self.assertRaisesRegex(WorkflowError, "unknown"):
            resources.acquire(self.run.parents[2], path, resource, "worker")
        self.assertFalse(resources._path(self.run.parents[2], resource).exists())
        write(resources._path(self.run.parents[2], resource), resources._lease(assignment, state, resource))
        with self.assertRaisesRegex(WorkflowError, "unknown"):
            with resources.consume(self.run.parents[2], path, resource, "worker"):
                self.fail("resource effect must not run")
        resources.release(self.run.parents[2], path, resource, "worker")
        self.assertEqual(read(resources._path(self.run.parents[2], resource))["status"], "released")

    def test_fresh_runtime_scope_survives_idempotence_and_reacquire_has_new_nonce(self):
        assignment, state, path, resource = self.runtime_fixture()
        subject = owner.runtime_subject(assignment, resource)
        self.admit(subject)
        self.reserve()
        resources.acquire(self.run.parents[2], path, resource, "worker")
        lease = resources._lease(assignment, state, resource)
        original = owner.runtime_binding(self.run, lease)
        resources.acquire(self.run.parents[2], path, resource, "worker")
        with resources.consume(self.run.parents[2], path, resource, "worker"):
            self.assertEqual(owner.runtime_binding(self.run, lease), original)
        resources.release(self.run.parents[2], path, resource, "worker")
        self.assertIsNone(owner.runtime_binding(self.run, lease))
        resources.acquire(self.run.parents[2], path, resource, "worker")
        self.assertNotEqual(owner.runtime_binding(self.run, lease)["nonce"], original["nonce"])

    def test_preexisting_lease_cannot_be_retroactively_scoped(self):
        assignment, state, path, resource = self.runtime_fixture()
        resources.acquire(self.run.parents[2], path, resource, "worker")
        self.admit(owner.runtime_subject(assignment, resource))
        # A final claim is synthetic here to test the direct use boundary; its
        # actual reserve would already reject this pre-existing unbound lease.
        self.admit()
        with mock.patch.object(resources, "active_leases", return_value=[]):
            self.reserve()
        with self.assertRaisesRegex(WorkflowError, "retrospectively"):
            resources.acquire(self.run.parents[2], path, resource, "worker")

    def test_interrupted_scope_before_lease_allows_only_exact_continuation(self):
        assignment, state, path, resource = self.runtime_fixture()
        self.admit(owner.runtime_subject(assignment, resource))
        lease = resources._lease(assignment, state, resource)
        owner.runtime_admission(self.run, assignment, lease)
        first = owner.runtime_binding(self.run, lease)
        resources.acquire(self.run.parents[2], path, resource, "worker")
        self.assertEqual(owner.runtime_binding(self.run, lease), first)
        with self.assertRaisesRegex(WorkflowError, "exact reconciliation"):
            owner.runtime_admission(self.run, assignment, lease, before_lease={"status": "foreign"})

    def test_interrupted_release_blocks_access_but_exact_owner_cleanup_remains_possible(self):
        assignment, state, path, resource = self.runtime_fixture()
        self.admit(owner.runtime_subject(assignment, resource))
        resources.acquire(self.run.parents[2], path, resource, "worker")
        lease = resources._lease(assignment, state, resource)
        owner.runtime_released(self.run, lease)  # Crash before canonical lease publication.
        with self.assertRaisesRegex(WorkflowError, "canonical cleanup"):
            with resources.consume(self.run.parents[2], path, resource, "worker"):
                self.fail("unfinished release cannot regain access")
        resources.release(self.run.parents[2], path, resource, "worker")
        resources.acquire(self.run.parents[2], path, resource, "worker")
        self.assertIsNotNone(owner.runtime_binding(self.run, lease))

    def test_direct_wave_producer_reservation_denies_unknown_and_allows_exact_scope(self):
        self.reserve()
        target = {**self.peer()["target"], "task_id": None}
        cwd = Path(self.coordinators["FEAT-002"]["integration_worktree"])
        with mock.patch.object(validation, "target", return_value=(target, cwd)), \
                mock.patch.object(validation, "load_frozen_plan", return_value=self.plan), \
                mock.patch.object(validation, "_run_check", return_value={"outcome": "passed", "local_group_quiescent": True}) as check:
            with self.assertRaisesRegex(WorkflowError, "unknown"):
                validation.produce(self.run, "FEAT-002", "WAVE-001", session="root")
            check.assert_not_called()
            self.assertEqual(list((validation._root(self.run, "FEAT-002") / "operations").glob("*.json")), [])
            subject = owner.validation_subject(self.run, "FEAT-002", "WAVE-001", target=target, cwd=cwd, plan=self.plan)
            self.admit(subject)
            result = validation.produce(self.run, "FEAT-002", "WAVE-001", session="root")
            self.assertEqual(result["outcome"], "passed")
            check.assert_called_once()
            original = read(validation._root(self.run, "FEAT-002") / "operations" / (validation.digest(target) + ".json"))
            self.assertEqual(original["effect_authorization"], owner.effect_binding(self.run, subject))

    def runtime_inventory(self, assignment, state):
        key = ("FEAT-002", "WAVE-001", "TASK-001")
        self.patches.enter_context(mock.patch.object(claims, "inventory", return_value=({key: self.tasks[key]}, {key}, set(), {})))
        self.patches.enter_context(mock.patch.object(engine, "_assert_current_assignment"))
        write(engine.assignment_path(self.run, *key), assignment)
        write(engine.task_path(self.run, *key), state)

    def test_runtime_first_unbound_scope_denies_final_before_claim(self):
        assignment, state, path, resource = self.runtime_fixture()
        self.runtime_inventory(assignment, state)
        resources.acquire(self.run.parents[2], path, resource, "worker")
        self.admit()
        with self.assertRaisesRegex(WorkflowError, "no original effect scope"):
            owner.reserve(self.run, self.identity, self.cwd, self.plan, coordinator_sha=objectives.session_hash("root"))
        self.assertEqual(owner._claims(self.run), [])

    def test_consume_first_allows_disjoint_final_without_waiting_on_use_lock(self):
        assignment, state, path, resource = self.runtime_fixture()
        self.runtime_inventory(assignment, state)
        self.admit(owner.runtime_subject(assignment, resource))
        resources.acquire(self.run.parents[2], path, resource, "worker")
        entered, stop = threading.Event(), threading.Event()
        def consume():
            with resources.consume(self.run.parents[2], path, resource, "worker"):
                entered.set()
                if not stop.wait(5):
                    raise AssertionError("test did not release owned resource effect")
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(consume)
            try:
                self.assertTrue(entered.wait(2))
                # Admit the root review before taking the ordinary producer P.
                self.admit()
                with lock(self.run.parent):
                    authorization = owner.reserve(self.run, self.identity, self.cwd, self.plan, coordinator_sha=objectives.session_hash("root"))
                self.assertEqual(authorization["authorization"]["mode"], "checkout-local")
                self.assertFalse(future.done())
            finally:
                stop.set()
            future.result(timeout=2)


class RealGitIsolationLifecycle(unittest.TestCase):
    def test_full_candidate_producer_release_and_historical_receipt(self):
        f = fixtures.GitLifecycleTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.addCleanup(f.tearDown)
        f.plan.write_text(f.plan.read_text().split("### TASK-002")[0])
        f.complete_first_wave()
        subject = owner.validation_subject(f.run_dir, "FEAT-001")
        declaration = review(subject)
        import shutil
        tool = Path(shutil.which("git")).resolve()
        declaration["tools"][str(tool)] = owner._regular_hash(tool, tool=True)
        owner.admit_review(f.run_dir, "FEAT-001", declaration, session="deterministic-coordinator")
        with mock.patch.object(validation, "_publish", side_effect=OSError("synthetic receipt publication cut")):
            with self.assertRaisesRegex(OSError, "publication cut"):
                validation.produce(f.run_dir, "FEAT-001", None, None, session="deterministic-coordinator")
        self.assertEqual(len(owner.active_claims(f.run_dir)), 1)
        with mock.patch.object(validation, "_run_check", side_effect=AssertionError("replay must not rerun")):
            result = validation.produce(f.run_dir, "FEAT-001", None, None, session="deterministic-coordinator")
        self.assertEqual(result["outcome"], "passed")
        self.assertEqual(owner.active_claims(f.run_dir), [])
        repeat = validation.produce(f.run_dir, "FEAT-001", None, None, session="deterministic-coordinator")
        self.assertEqual(result, repeat)
        operation = validation.digest(subject["target"])
        record = read(validation._root(f.run_dir, "FEAT-001") / "operations" / (operation + ".json"))
        self.assertEqual(record["authorization"]["mode"], "checkout-local")
        self.assertTrue((owner._root(f.run_dir) / "claims" / operation / "release.json").exists())

    def test_real_independent_claimed_peer_and_final_checks_overlap(self):
        f = fixtures.GitLifecycleTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.addCleanup(f.tearDown)
        session = "deterministic-coordinator"
        from workflow_factory import activate
        from workflow_capacity import policy, digest as policy_digest
        run = read(f.run_dir / "run.json")
        write(f.run_dir / "current-state.json", {"state_version": 2, "run_id": f.run_dir.name,
            "project_id": run["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
            "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        activate(f.run_dir, expected_policy=policy_digest(policy(f.run_dir, worker_limit=2, initialize=True)), session=session)
        def start_assignment(assignment, wave, session=None):
            native = session or f"test-session-{wave}-{assignment['task_id']}"
            args = (f.run_dir, assignment["execution_id"], wave, assignment["task_id"], assignment["assignment_digest"])
            engine.arm_task(*args, next_session_sha256=objectives.session_hash(native))
            return engine.start_task(*args, native, Path(assignment["scope_cwd"]))
        f.start_assignment = start_assignment
        f.plan.write_text(f.plan.read_text().split("### TASK-002")[0])
        f.complete_first_wave()
        plan = f.plan.with_name("FEAT-002.plan.v1.md")
        plan.write_text(f.plan.read_text().replace("FEAT-001", "FEAT-002")
                        .replace("src/a.py", "src/peer.py").replace("code:a", "code:peer"))
        first_task = plan.read_text().split("### TASK-001", 1)[1]
        plan.write_text(plan.read_text() + "### TASK-002" + first_task.replace("src/peer.py", "src/peer2.py").replace("code:peer", "code:peer2"))
        plan.with_suffix(".md.lock").write_text("locked\n")
        from test_workflow_fixture import prepare_execution
        prepare_execution(f.run_dir, f.project, "FEAT-002", plan, 2, session=session)
        engine.seal_tdd_base(f.run_dir, "FEAT-002", "test: independent baseline")
        fixtures.write_private(f.run_dir / "host-capacity.json", fixtures.capacity_fixture(f.run_dir, 2))
        assignments = engine.prepare_wave(f.run_dir, "FEAT-002", "WAVE-001")
        self.assertEqual(len(assignments), 2)
        assignment, late = assignments
        args = (f.run_dir, "FEAT-002", "WAVE-001", "TASK-001", assignment["assignment_digest"])
        engine.arm_task(*args, next_session_sha256=objectives.session_hash("independent-peer"))
        engine.start_task(*args, "independent-peer", Path(assignment["scope_cwd"]))
        peer = Path(assignment["worktree"]) / "src/peer.py"
        peer.parent.mkdir(exist_ok=True)
        peer.write_text("PEER = 'original active source'\n")
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            validation.target(f.run_dir, "FEAT-001", None, None)
        subject = owner.validation_subject(f.run_dir, "FEAT-001")
        declaration = review(subject)
        import shutil
        tool = Path(shutil.which("git")).resolve()
        declaration["tools"][str(tool)] = owner._regular_hash(tool, tool=True)
        owner.admit_review(f.run_dir, "FEAT-001", declaration, session=session)
        original = peer.read_bytes()
        worker_root = Path(assignment["worktree"])
        expected_branch = engine.branch(worker_root)
        final_branch = engine._load_coordinator(f.run_dir, "FEAT-001")["integration_branch"]
        fixtures.git(worker_root, "symbolic-ref", "HEAD", "refs/heads/" + final_branch)
        try:
            with mock.patch.object(validation, "_run_check", side_effect=AssertionError("shared ref cannot launch")):
                with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "branch ownership"):
                    validation.produce(f.run_dir, "FEAT-001", None, session=session)
            self.assertEqual(owner._claims(f.run_dir), [])
        finally:
            fixtures.git(worker_root, "symbolic-ref", "HEAD", "refs/heads/" + expected_branch)
        self.assertEqual(peer.read_bytes(), original)
        real_check = validation._run_check
        observations = []
        def observed_check(*args, **kwargs):
            fixtures.write_private(f.run_dir / "host-capacity.json", fixtures.capacity_fixture(f.run_dir, 2))
            late_args = (f.run_dir, "FEAT-002", "WAVE-001", "TASK-002", late["assignment_digest"])
            engine.arm_task(*late_args, next_session_sha256=objectives.session_hash("late-independent-peer"))
            engine.start_task(*late_args, "late-independent-peer", Path(late["scope_cwd"]))
            active = claims.inventory(f.run_dir)[1]
            observations.append((len(owner.active_claims(f.run_dir)),
                {("FEAT-002", "WAVE-001", "TASK-001"), ("FEAT-002", "WAVE-001", "TASK-002")} <= active))
            return real_check(*args, **kwargs)
        with mock.patch.object(validation, "_run_check", side_effect=observed_check):
            result = validation.produce(f.run_dir, "FEAT-001", None, session=session)
        self.assertEqual(result["outcome"], "passed")
        self.assertEqual(observations, [(1, True)])
        self.assertEqual(peer.read_bytes(), original)
        self.assertEqual(read(engine.task_path(f.run_dir, "FEAT-002", "WAVE-001", "TASK-001"))["status"], "running")
        self.assertEqual(owner.active_claims(f.run_dir), [])

    def test_preparing_claim_cut_has_counted_recovery_without_evaluator_or_retry(self):
        f = fixtures.GitLifecycleTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.addCleanup(f.tearDown)
        f.plan.write_text(f.plan.read_text().split("### TASK-002")[0])
        f.complete_first_wave()
        run, execution, session = f.run_dir, "FEAT-001", "deterministic-coordinator"
        subject = owner.validation_subject(run, execution)
        declaration = review(subject)
        import shutil
        tool = Path(shutil.which("git")).resolve()
        declaration["tools"][str(tool)] = owner._regular_hash(tool, tool=True)
        owner.admit_review(run, execution, declaration, session=session)
        original_write = validation.write
        def cut(path, value, **kwargs):
            if value.get("status") == "running" and value.get("target") == subject["target"]:
                raise OSError("synthetic cut after claim before running")
            return original_write(path, value, **kwargs)
        with mock.patch.object(validation, "write", side_effect=cut), \
                mock.patch.object(validation, "_run_check", side_effect=AssertionError("preparing cannot execute")):
            with self.assertRaisesRegex(OSError, "after claim"):
                validation.produce(run, execution, None, session=session)
        identity = subject["target"]
        operation_id = validation.digest(identity)
        root = validation._root(run, execution)
        operation = root / "operations" / (operation_id + ".json")
        original = read(operation)
        original_bytes = operation.read_bytes()
        self.assertEqual(original["status"], "preparing")
        self.assertNotIn("outcomes", original)
        self.assertEqual(len(owner.active_claims(run)), 1)
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "prior validation failed"):
            validation.produce(run, execution, None, session=session)
        from test_workflow_fixture import phase_checkpoint
        from test_workflow_continuation import rc, repairs
        import workflow_validation_recovery as recovery
        raw_sha = hashlib.sha256(original_bytes).hexdigest()
        payload = {**repairs.failure_payload(proposed="VALIDATION_DEFECT", commit=identity["head"],
                   component="validation-preparation"), "phase": "sdlc-validate-codes",
                   "evidence_digests": {"operation": "sha256:" + raw_sha}}
        phase_checkpoint(run, {"fingerprint_ids": [f"{k}:{v}" for k, v in payload["fingerprints"].items()]},
                         execution_id=execution, session=session)
        event = rc.record_failure_event(run, payload)["event"]
        classification = rc.classify_failure(run, execution, event["event_id"])["classification"]
        attempt = rc.begin_remediation(run, execution, classification["classification_id"], "localized",
            "Reconcile the original non-executing reservation.", "evidence/preparation-recovery.json")["attempt"]
        observation = {"schema": "workflow/validation-termination-v1", "operation_sha256": raw_sha,
            "observer_session_sha256": objectives.session_hash(session), "native_handle": "synthetic-preparer",
            "status": "terminated", "local_group_quiescent": True, "resources_quiescent": True,
            "observation": "Synthetic original preparation process terminated; no evaluator launched.", "evidence": {}}
        for kind in ("producer", "processes", "resources"):
            path = run / "evidence" / (kind + ".json")
            write(path, {"operation_id": operation_id, "observer_session_sha256": objectives.session_hash(session),
                         "status": "terminated" if kind == "producer" else "quiescent", "native_handle": "synthetic-preparer"})
            observation["evidence"][kind] = {"path": str(path.relative_to(run)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        evidence = root / "terminations" / (operation_id + ".json")
        helper_review = run / "context/validation-helper-review.json"
        write(helper_review, {"files": {}, "code_review": "passed", "security_review": "passed",
                              "checks": [{"command": "synthetic original helper", "outcome": "passed"}]})
        write(evidence, {**observation, "local_group_quiescent": False})
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            recovery.reconcile(run, execution, operation_id, evidence, helper_review, session=session)
        self.assertEqual(operation.read_bytes(), original_bytes)
        dispatch = rc._repair_root(run, execution) / "dispatches" / (attempt["dispatch_id"] + ".json")
        original_dispatch = dispatch.read_bytes()
        write(evidence, observation)
        result = recovery.reconcile(run, execution, operation_id, evidence, helper_review, session=session)
        self.assertEqual(result["acceptance"], "not-established")
        self.assertEqual(owner.active_claims(run), [])
        self.assertEqual(dispatch.read_bytes(), original_dispatch)
        self.assertEqual(read(root / "recoveries" / (operation_id + ".json"))["original_bytes"], original_bytes.decode())
        self.assertNotIn("receipt", read(operation))
        self.assertEqual(recovery.reconcile(run, execution, operation_id, evidence, helper_review, session=session), result)
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "prior validation failed"):
            validation.produce(run, execution, None, session=session)


if __name__ == "__main__":
    unittest.main()
