#!/usr/bin/env python3
"""Real-Git composition of fresh spec admission and harness execution targeting."""

from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
for directory in (
    Path(__file__).parent,
    ROOT / "worktree/scripts",
    ROOT / "maintain-project-specs/scripts",
    ROOT / "sdlc-start/scripts",
):
    sys.path.insert(0, str(directory))

import workflow_objectives as objectives  # noqa: E402 — verified runtime support precedes imports
import workflow_refinement as refinement  # noqa: E402 — verified runtime support precedes imports
import workflow_resources as resources  # noqa: E402 — verified runtime support precedes imports
import workflow_impact as impact  # noqa: E402
import workflow_execution as execution  # noqa: E402
from project_specs_lib.transaction import publish_spec_pair  # noqa: E402
from test_workflow_execution import REQUIREMENTS, DESIGN, PLAN, finish_task as fixture_finish  # noqa: E402
import three_tier_lifecycle as lifecycle  # noqa: E402


def fixture_phase_execution(phase):
    return None if phase == "sdlc-start" or phase in lifecycle.three_tier_program.REVISION_PHASES else "FEAT-001"
import three_tier_target as target  # noqa: E402
from git_fixture_environment import isolated_git_configuration  # noqa: E402
import initialize_phase  # noqa: E402

PLAN = PLAN.replace("exact: src/", "exact: project-a/src/")


def private_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(value))
    path.chmod(0o600)


from test_workflow_fixture import prepare_execution as fixture_prepare_execution, replan_future as fixture_replan_future, complete_wave as fixture_complete_wave  # noqa: E402

class BrowserRepairAuthorityTests(unittest.TestCase):
    """Real repair-owner records; only native registration/Git observation are synthetic."""
    def setUp(self):
        sys.path.insert(0, str(ROOT / "sdlc-classify-failure/scripts"))
        import repair_control
        import test_repair_control
        self.owner = repair_control
        self.helpers = test_repair_control
        self.fixture = test_repair_control.RepairControlTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.run = self.fixture.run_dir.resolve()
        self.head = "b" * 40
        self.fingerprints = {"requirements": "sha256:" + "2" * 64,
                             "design": "sha256:" + "3" * 64, "plan": "sha256:" + "4" * 64,
                             "basis": "sha256:" + "d" * 64}
        self.current = {"current_execution": "FEAT-001", "current_phase": "sdlc-evaluate",
                        "fingerprint_ids": [key + ":" + value for key, value in self.fingerprints.items()]}
        private_json(self.run / "current-state.json", self.current)
        # This repair-ledger fixture has synthetic registration and no phase store.
        self.enterContext(mock.patch("workflow_phase.current", return_value=self.current))
        self.state = {"run_root": str(self.run.parent)}
        self.target = {"execution_id": "FEAT-001", "run_id": self.run.name,
                       "head": self.head, "basis_sha256": "d" * 64, "phase": "sdlc-evaluate"}
        self.enterContext(mock.patch.object(target, "_registration",
                          return_value=(None, None, None, None, self.run, self.current, None)))
        self.enterContext(mock.patch.object(repair_control, "_current_revalidation_commit", return_value=self.head))

    def repair(self, ordinal):
        event = self.fixture.record_event(self.helpers.failure_payload(operation=f"repair-{ordinal}",
            independent="This independent fixture cause persists after the earlier defect is repaired."))
        classification = self.fixture.classify(event)
        attempt = self.owner.begin_remediation(self.run, "FEAT-001", classification["classification_id"],
                    "localized", "Correct the proven isolated defect.", "evidence/repair.json")
        return self.owner.complete_remediation(self.run, "FEAT-001", attempt["attempt"]["dispatch_id"],
                    "succeeded", "evidence/oracle.json")["control"]

    def gate(self, surface, index):
        payload = self.helpers.revalidation_payload(self.run, surface, index,
                    commit=self.head, fingerprints=self.fingerprints)
        for path in (self.run / "evidence").rglob("*.json"):
            path.chmod(0o600)
        return self.owner.record_revalidation(self.run, payload)

    def observe(self, binding=None, complete=False):
        return target.browser_revalidation(self.state, self.target, skills_root=ROOT, agent="codex",
                                           binding=binding, require_complete=complete)

    def test_independent_repairs_invalidate_completed_historical_binding(self):
        for ordinal in range(1, 5):
            self.repair(ordinal)
        before = self.owner._load_control(self.run, "FEAT-001")
        self.assertEqual(before["feature_dispatches"], 4)
        from workflow_candidate import _repair_binding
        checkpoint_binding = _repair_binding(self.run, "FEAT-001")
        self.assertEqual(_repair_binding(self.run, "FEAT-001"), checkpoint_binding)
        self.assertEqual(self.owner._load_control(self.run, "FEAT-001"), before)
        with self.assertRaisesRegex(target.TargetError, "current counted evaluation gate"):
            self.observe()
        self.gate("validation", 0)
        with self.assertRaisesRegex(execution.ExecutionError, "before its first revalidation gate"):
            _repair_binding(self.run, "FEAT-001")
        self.gate("tests", 1)
        binding = self.observe()
        self.assertEqual(self.observe(binding), binding)
        with self.assertRaisesRegex(target.TargetError, "no completed"):
            self.observe(binding, complete=True)
        self.gate("evaluation", 2)
        self.assertEqual(self.observe(binding, complete=True), binding)
        self.assertEqual(self.owner._load_control(self.run, "FEAT-001")["feature_dispatches"], 4)
        with self.assertRaises(target.TargetError):
            self.observe({**binding, "repair_dispatch_id": "f" * 64}, complete=True)
        self.repair(5)
        self.assertEqual(self.owner._load_control(self.run, "FEAT-001")["feature_dispatches"], 5)
        with self.assertRaises(target.TargetError):
            self.observe(binding, complete=True)
        self.gate("validation", 0)
        self.gate("tests", 1)
        replacement = self.observe()
        self.assertNotEqual(replacement, binding)
        self.gate("evaluation", 2)
        self.assertEqual(self.observe(replacement, complete=True), replacement)
        with self.assertRaises(target.TargetError):
            self.observe(binding, complete=True)

    def test_stale_target_and_missing_gate_source_cannot_qualify(self):
        self.repair(1)
        self.gate("validation", 0)
        self.gate("tests", 1)
        binding = self.observe()
        self.target["head"] = "c" * 40
        with self.assertRaises(target.TargetError):
            self.observe()
        with self.assertRaises(target.TargetError):
            self.observe(binding)
        self.target["head"] = self.head
        self.gate("evaluation", 2)
        (self.run / "evidence/FEAT-001/evaluation.json").unlink()
        with self.assertRaises(target.TargetError):
            self.observe(binding, complete=True)


class ThreeTierTargetTests(unittest.TestCase):
    def claim_fresh(self, accepted, hq_session, coordinator):
        import workflow_hq as hq
        run = Path(accepted["run_dir"])
        nonce = hq.arm(run, hq_session, 1)["launch"]["nonce"]
        hq.bind(run, hq_session, 1, nonce, coordinator)
        hq.claim(run, self.home, coordinator, nonce)
        hq.finish(run, coordinator, 1)
        return hq.resume(run, self.home, coordinator)

    def setUp(self):
        self.enterContext(isolated_git_configuration())
        # This composition fixture qualifies role/target records, not live CPU
        # admission. The resource owner's tests cover its real policy; live
        # verification continues to sample the host without this test seam.
        from test_workflow_fixture import cpu_observation
        self.enterContext(mock.patch("workflow_capacity._cpu_sample", side_effect=lambda *_: cpu_observation()))
        self.temporary = tempfile.TemporaryDirectory(
            dir=Path(tempfile.gettempdir()).resolve()
        )
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "verification"
        with (
            mock.patch.object(
                lifecycle,
                "require_command",
                side_effect=["29.0", "5.0", "git version 2.50"],
            ),
            mock.patch.object(
                lifecycle, "detect_browser", return_value=("chrome", "Google Chrome")
            ),
        ):
            self.state = lifecycle.prepare(self.root)
        self.repo = Path(self.state["project_root"])
        self.logical = Path(self.state["selected_project_root"])
        self.project = self.logical
        self.home = Path(self.state["private_root"]) / "codex-home"
        self.environment = mock.patch.dict(
            os.environ, {**lifecycle.owned_git_origin.environment(self.repo), "CODEX_HOME": str(self.home), "SKILLS_AGENT": "codex", "CODEX_THREAD_ID": "target-root"}
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        initial = objectives.accept(self.project, self.home, 'agentic-sdlc', 'target-hq', {
            'outcome':'Implement the planned behavior', 'scope':['fixture project'], 'constraints':[],
            'acceptance_criteria':['observable behavior passes'], 'clarifications':[],
            'provenance':{'kind':'direct_request','source_sha256':'a'*64}},
            max_parallel_workers=1, hq_session="target-hq")
        initial = self.claim_fresh(initial, "target-hq", "target-root")
        self.project = Path(initial['project_root'])
        self.run = Path(initial['run_dir'])
        self.run_id = self.run.name
        self.manifest = self.run.parent / 'project.json'
        initialized = initialize_phase.initialize(self.project)
        self.assertEqual(initialized['status'], 'INITIALIZED')
        self.base = self.git("rev-parse", "HEAD")
        self.startup_observation = target.observe_startup(
            self.state, skills_root=ROOT, agent="codex", coordinator_session="target-root"
        )
        relative = "evidence/phases/sdlc-start.json"
        private_json(
            Path(self.state["run_root"]) / relative,
            {"execution_id": fixture_phase_execution("sdlc-start"),
                "schema": lifecycle.PHASE_RESULT_SCHEMA,
                "phase": "sdlc-start",
                "status": "PASS",
                "verification_id": self.state["verification_id"],
                "baseline_sha": self.base,
                "recorded_head": self.base,
                "objective_sha256": self.startup_observation["objective_sha256"],
                "basis_sha256": None,
                "assertions": lifecycle.PHASE_REQUIRED_ASSERTIONS["sdlc-start"],
            },
        )
        self.state = lifecycle.record_phase(
            self.root, "sdlc-start", "PASS", "Exact hook registration observed.", [relative],
            coordinator_session="target-root",
        )
        # The synthetic coordinator selects its feature in a new checkpoint;
        # preserve the immutable startup checkpoint and its observation receipt.
        current = json.loads((self.run / 'current-state.json').read_text())
        current['current_execution'] = 'FEAT-001'
        ordinal = int(current['checkpoint_id'].removeprefix('checkpoint-')) + 1
        current['checkpoint_id'] = f'checkpoint-{ordinal:04d}'
        private_json(self.run / 'checkpoints' / (current['checkpoint_id'] + '.json'),
                     initialize_phase._checkpoint(current))
        private_json(self.run / 'checkpoints/latest.json', initialize_phase._pointer(current))
        private_json(self.run / 'current-state.json', current)
        publish_spec_pair(
            self.project,
            requirements_candidate=REQUIREMENTS.encode(),
            design_candidate=DESIGN.encode(),
            expected_git_head=self.base,
            expected_requirements_sha256="absent",
            expected_design_sha256="absent",
            operation_id="initial-spec-admission",
        )
        value = refinement.refinement(self.run)
        from project_specs_lib.impact import statement_inventory
        claim = {key: value[key] for key in ('objective_id','revision','intent_sha256')}
        claim.update(schema=impact.CLAIM_SCHEMA, declared_effects=['design','requirements'],
                     declared_plan_action='replan_required', dispositions=[{
                         'statement': item['key'], 'disposition':'changed_contract',
                         'requirements':['REQ-001'],'design':['FEAT-001'],
                         'effects':['design','requirements'],'reason':None}
                         for item in statement_inventory(value['extracted'])])
        self.claim = claim

    def git(self, *arguments, path=None):
        return subprocess.run(
            ["git", "-C", str(path or self.project), *arguments],
            check=True,
            text=True,
            capture_output=True,
        ).stdout.strip()

    def test_execution_rejects_empty_hook_ownership_record(self):
        self.admit_and_prepare()
        lock = self.manifest.parent / "active.lock"
        lock.write_text("")
        lock.chmod(0o600)
        with self.assertRaises(target.TargetError):
            self.resolve()

    def test_explicit_new_session_continuation_preserves_startup_and_phase_evidence(self):
        coordinator = self.admit_and_prepare()
        startup = dict(self.state['workflow_startup'])
        import workflow_hq as hq
        hq.continue_project(self.logical, self.home, "continued-hq")
        hq.observe(self.run, "continued-hq", 2, {"schema": hq.OBSERVATION,
            "native_session": "target-root",
            "session_sha256": objectives.session_hash("target-root"), "status": "ended",
            "source": "codex-native", "evidence_sha256": "b" * 64})
        nonce = hq.arm(self.run, "continued-hq", 2)["launch"]["nonce"]
        hq.bind(self.run, "continued-hq", 2, nonce, "continued-root")
        hq.claim(self.run, self.home, "continued-root", nonce)
        hq.finish(self.run, "continued-root", 2)
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "continued-root"}):
            continued = hq.resume(self.run, self.home, "continued-root")
        self.assertEqual(continued['run_dir'], str(self.run))
        # The original native session may bind another objective after handoff.
        old_binding = self.home / 'sdlc-runs/bindings' / (objectives.session_hash('target-root') + '.json')
        private_json(old_binding, {'schema': 'foreign-binding'})
        with mock.patch.dict(os.environ, {'CODEX_THREAD_ID': 'continued-root'}):
            self.assertEqual(self.resolve()['path'], str(Path(coordinator['integration_worktree']) / 'project-a'))
            objective_sha, basis_sha = lifecycle.phase_identity(self.state, 'sdlc-implement-plan')
            self.assertEqual(objective_sha, self.startup_observation['objective_sha256'])
            self.assertEqual(len(basis_sha), 64)
        self.assertEqual(self.state['workflow_startup'], startup)

    def test_startup_receipt_is_bound_and_cannot_be_retrofitted(self):
        observed = target.validate_startup_receipt(self.state)
        self.assertEqual(observed["run_id"], self.run_id)
        self.assertEqual(observed["source_state_discovery"], "MATCH")
        self.state.pop("workflow_startup")
        lifecycle.update_state(self.root, self.state)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "exactly once"):
            lifecycle.record_phase(
                self.root, "sdlc-start", "PASS", "Late observation.",
                ["evidence/phases/sdlc-start.json"],
                coordinator_session="target-root",
            )
        self.admit_and_prepare()
        with self.assertRaisesRegex(target.TargetError, "too late"):
            target.observe_startup(self.state, skills_root=ROOT, agent="codex", coordinator_session="target-root")

    def test_execution_rejects_mismatched_hook_owner(self):
        self.admit_and_prepare()
        lock_path = self.manifest.parent / "active.lock"
        lock = json.loads(lock_path.read_text())
        for field, value in (("run_id", "run-foreign"), ("project_root", "/foreign"), ("owner_session_hash", "")):
            with self.subTest(field=field):
                private_json(lock_path, {**lock, field: value})
                with self.assertRaises(target.TargetError):
                    self.resolve()
        private_json(lock_path, lock)
        self.resolve()

    def admit_and_prepare(self, *, wave_check=None):
        refinement.ready(self.run)
        # Execute the documented initial admission: only the new canonical pair is dirty.
        canonical = {"project-a/docs/requirements.md", "project-a/docs/design.md"}
        self.assertEqual(
            set(self.git("ls-files", "--others", "--exclude-standard", path=self.project.parent).splitlines()),
            canonical,
        )
        self.assertEqual(self.git("diff", "--name-only"), "")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.git("add", "-A")
        self.assertEqual(
            set(self.git("diff", "--cached", "--name-only").splitlines()), canonical
        )
        for name in canonical:
            self.assertEqual(
                self.git("show", ":" + name), (self.project.parent / name).read_text().strip()
            )
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        plans = self.run / "plans"
        plans.mkdir(mode=0o700, exist_ok=True)
        plan = plans / "FEAT-001-v1.md"
        plan.write_text(PLAN.split("### TASK-002")[0].replace('- Conflict domains: code:a',
            '- Conflict domains: runtime:sdlc-three-tier-' + self.state['verification_id']))
        plan.chmod(0o600)
        plan.with_suffix(".md.lock").write_text("locked\n")
        plan.with_suffix(".md.lock").chmod(0o600)
        if wave_check is not None:
            from test_workflow_fixture import seed_validation
            from workflow_validation import plan_path
            seed_validation(plan)
            validation = json.loads(plan_path(plan).read_text())
            validation["wave_checks"] = [wave_check]
            private_json(plan_path(plan), validation)
        # Exercise the preparation owner; a fixture commit would pre-satisfy
        # the exact product transition this composition test must observe.
        refinement.settle(self.run, self.claim)
        coordinator = fixture_prepare_execution(self.run, self.project, "FEAT-001", plan, 1, session="target-root")
        contract = self.git("rev-parse", "HEAD")
        self.assertEqual(self.git("rev-list", "--parents", "-n", "1", contract).split(),
                         [contract, self.base])
        self.assertEqual(coordinator["base_head"], contract)
        intent = json.loads((self.run / "contract-commits/FEAT-001.json").read_text())
        self.assertEqual(intent["parent"], self.base)
        self.assertEqual(self.git("status", "--porcelain"), "")
        return coordinator

    def resolve(self, **kwargs):
        return target.resolve_target(
            self.state, skills_root=ROOT, agent="codex", **kwargs
        )

    def unsealed_classifier_fixture(self):
        coordinator = self.admit_and_prepare()
        integration = Path(coordinator["integration_worktree"]) / "project-a"
        document = integration / "README.md"
        document.write_text("Documentation awaiting its normal final seal.\n")
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        private_json(current_path, {**current, "current_phase": "sdlc-classify-failure"})
        return coordinator, integration, document

    def record_observed_phase(self, phase):
        observation = ({"phase_observation": phase, "require_clean": False}
                       if phase in {"sdlc-classify-failure", "sdlc-tdd", "sdlc-prepare-execution"} else {})
        selected = self.resolve(**observation)
        relative = f"evidence/phases/{phase}.json"
        private_json(Path(self.state["run_root"]) / relative, {"execution_id": fixture_phase_execution(phase),
            "schema": lifecycle.PHASE_RESULT_SCHEMA, "phase": phase, "status": "PASS",
            "verification_id": self.state["verification_id"], "baseline_sha": self.base,
            "recorded_head": selected["head"], "objective_sha256": self.startup_observation["objective_sha256"],
            "basis_sha256": selected["basis_sha256"], "assertions": lifecycle.PHASE_REQUIRED_ASSERTIONS[phase],
        })
        self.state = lifecycle.record_phase(self.root, phase, "PASS", "Deterministic owner observation.", [relative])
        return self.state["phases"][-1]

    def pending_design_fixture(self, *, observe_preparation=False, test_revision=False):
        """Reach the observed native boundary through real owners; exits are synthetic."""
        from test_workflow_execution import GitLifecycleTests
        from workflow_state import read
        from workflow_publication import _basis
        import workflow_revision as revision

        coordinator = self.admit_and_prepare()
        integration = Path(coordinator["integration_worktree"]) / "project-a"
        if observe_preparation:
            self.record_observed_phase("sdlc-prepare-execution")
        (integration / "test_contract.py").write_text("def test_contract():\n    assert False\n")
        parent = execution.seal_tdd_base(self.run, "FEAT-001", "Test-only pending revision fixture")["integration_head"]
        assignment = execution.prepare_wave(self.run, "FEAT-001", "WAVE-001")[0]
        worker = GitLifecycleTests()
        worker.run_dir, worker.session = self.run, "target-root"
        worker.result_start(assignment)
        worker.result_write(assignment)
        _, termination, _ = worker.result_ingest(assignment, "blocked")
        before = {kind: hashlib.sha256((integration / "docs" / f"{kind}.md").read_bytes()).hexdigest()
                  for kind in ("requirements", "design")}
        scripts = ROOT / "sdlc-classify-failure/scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        import repair_control
        from test_repair_control import failure_payload, design_diagnosis

        payload = failure_payload(proposed="TEST_DEFECT" if test_revision else "UNKNOWN_DEFECT",
                                  cause_status="proven" if test_revision else "unknown",
                                  commit=parent, lifecycle="active_task")
        payload["phase"] = "sdlc-implement-plan"
        payload["fingerprints"] = {**{key: "sha256:" + value for key, value in before.items()},
                                   "plan": "sha256:" + coordinator["plan_digest"],
                                   "basis": "sha256:" + _basis(self.run, "FEAT-001")}
        event = repair_control.record_failure_event(self.run, payload)["event"]
        diagnosis = (None if test_revision else
                     repair_control.record_diagnosis(self.run, design_diagnosis(event))["diagnosis"])
        classification = repair_control.classify_failure(
            self.run, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"] if diagnosis else None)["classification"]
        dispatch = repair_control.begin_remediation(
            self.run, "FEAT-001", classification["classification_id"], "localized" if test_revision else "design",
            "Correct the proven contract at its semantic owner.", "evidence/design-cause.json")["attempt"]
        if test_revision:
            prepared = revision.prepare_test_revision(
                self.run, "FEAT-001", classification["classification_id"], dispatch["dispatch_id"],
                [termination], ["project-a/test_contract.py"], "target-root")
        else:
            prepared = revision.prepare_design_revision(
                self.run, "FEAT-001", classification["classification_id"], dispatch["dispatch_id"],
                [termination], "target-root")
        current = read(self.run / "current-state.json")
        private_json(self.run / "current-state.json", {**current, "current_phase": "sdlc-classify-failure"})
        return prepared, integration

    def test_material_design_replan_requires_fresh_classifier_and_preparation(self):
        import workflow_revision as revision
        from project_specs_lib.impact import statement_inventory

        prepared, integration = self.pending_design_fixture(observe_preparation=True)
        self.record_observed_phase("sdlc-classify-failure")
        phases = ("sdlc-prepare-execution", "sdlc-classify-failure")
        old = {phase: next(row for row in self.state["phases"] if row["phase"] == phase) for phase in phases}
        retained = {phase: (Path(self.state["run_root"]) / row["evidence"][0]).read_bytes()
                    for phase, row in old.items()}
        requirements = (integration / "docs/requirements.md").read_bytes()
        design = (integration / "docs/design.md").read_bytes().replace(
            b"Use coordinator-owned dependency waves and isolated workers.",
            b"Use coordinator-owned dependency waves and revised isolated worker contracts.")
        publish_spec_pair(
            integration, requirements_candidate=requirements, design_candidate=design,
            expected_git_head=prepared["parent"], expected_requirements_sha256=prepared["before"]["requirements"],
            expected_design_sha256=prepared["before"]["design"], operation_id="test-material-revision",
            expected_objective_sha256=prepared["objective_sha256"], expected_basis_sha256=prepared["basis_sha256"],
        )
        revision.seal_design_revision(self.run, "FEAT-001", prepared["revision_id"],
                                      "test-material-revision", "Correct the design", "target-root")
        value = refinement.refinement(self.run)
        claim = {key: value[key] for key in ("objective_id", "revision", "intent_sha256")}
        claim.update(schema=impact.CLAIM_SCHEMA, declared_effects=["design"],
                     declared_plan_action="replan_required", dispositions=[{
                         "statement": item["key"], "disposition": "changed_contract",
                         "requirements": ["REQ-001"], "design": ["FEAT-001"],
                         "effects": ["design"], "reason": None,
                     } for item in statement_inventory(value["extracted"])])
        refinement.settle(self.run, claim, execution_id="FEAT-001")
        plan = self.run / "plans/FEAT-001-v1.md"
        replacement = plan.with_name("FEAT-001-v2.md")
        original = plan.read_text()
        replacement.write_text(original.replace("Plan v1", "Plan v2") + "### TASK-002" +
                               original.split("### TASK-001", 1)[1].replace("src/a.py", "src/new.py"))
        replacement.with_suffix(".md.lock").write_text("locked\n")
        fixture_replan_future(self.run, "FEAT-001", replacement, 1, session="target-root")
        for phase in phases:
            with self.subTest(phase=phase), self.assertRaisesRegex(lifecycle.LifecycleError, "material identity"):
                lifecycle.validate_phase_pass_artifact(self.state, phase, old[phase]["evidence"], historical_entry=old[phase])
            fresh = self.record_observed_phase(phase)
            lifecycle.validate_phase_pass_artifact(self.state, phase, fresh["evidence"], historical_entry=fresh)
            self.assertEqual(fresh["attempt"], 2)
            self.assertEqual((Path(self.state["run_root"]) / old[phase]["evidence"][0]).read_bytes(), retained[phase])

    def test_pending_design_classifier_observation_is_read_only(self):
        prepared, integration = self.pending_design_fixture()
        boundary = Path(self.state["run_root"])

        def snapshot():
            return {str(path.relative_to(boundary)): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in boundary.rglob("*") if path.is_file()}

        before = snapshot()
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "independent-observer"}):
            selected = self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
            self.assertEqual(os.environ["CODEX_THREAD_ID"], "independent-observer")
        self.assertEqual(selected["path"], str(integration))
        self.assertEqual(selected["head"], prepared["parent"])
        self.assertEqual(selected["basis_sha256"], prepared["basis_sha256"])
        self.assertEqual(snapshot(), before)

    def test_pending_design_classifier_never_admits_runtime(self):
        self.pending_design_fixture()
        self.assertEqual(self.git("status", "--porcelain"), "")
        with self.assertRaisesRegex(target.TargetError, "stable pre-promotion"):
            self.resolve(require_clean=False)
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.run_owned_compose(self.state, ["build", "web"])
            command.assert_not_called()

    def test_pending_test_revision_is_observable_but_not_a_runtime_target(self):
        prepared, integration = self.pending_design_fixture(test_revision=True)
        coordinator_path = execution.coordinator_path(self.run, "FEAT-001")
        original = coordinator_path.read_bytes()
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "independent-observer"}):
            selected = self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        self.assertEqual(selected["path"], str(integration))
        self.assertEqual(selected["basis_sha256"], prepared["basis_sha256"])
        self.assertEqual(coordinator_path.read_bytes(), original)
        with self.assertRaisesRegex(target.TargetError, "stable pre-promotion"):
            self.resolve(require_clean=False)

    def test_pending_test_revision_tdd_output_is_observed_before_sealing(self):
        prepared, integration = self.pending_design_fixture(test_revision=True)
        tests = integration / "test_contract.py"
        tests.write_text("def test_contract():\n    assert True\n")
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        for checkpoint in ("sdlc-tdd", "tests_red", "tests_ready"):
            private_json(current_path, {**current, "current_phase": checkpoint})
            before = {str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*") if p.is_file()}
            with self.subTest(checkpoint=checkpoint):
                with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "independent-observer"}):
                    objective, basis = lifecycle.phase_identity(self.state, "sdlc-tdd")
                    selected = self.resolve(require_clean=False, phase_observation="sdlc-tdd")
                self.assertEqual(basis, prepared["basis_sha256"])
                self.assertEqual(objective, prepared["objective_sha256"])
                self.assertEqual(selected["head"], prepared["parent"])
                self.assertEqual({str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*")
                                  if p.is_file()}, before)
        entry = self.record_observed_phase("sdlc-tdd")
        self.assertEqual(entry["status"], "PASS")
        self.assertEqual(json.loads(execution.coordinator_path(self.run, "FEAT-001").read_text())["status"],
                         "test_revision_pending")
        with self.assertRaises(target.TargetError):
            self.resolve(require_clean=True, phase_observation="sdlc-tdd")
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.run_owned_compose(self.state, ["build", "web"])
            command.assert_not_called()

    def test_pending_test_tdd_observation_rejects_changed_scope_and_checkpoint(self):
        prepared, integration = self.pending_design_fixture(test_revision=True)
        current_path = self.run / "current-state.json"
        current = {**json.loads(current_path.read_text()), "current_phase": "tests_ready"}
        private_json(current_path, current)
        self.resolve(require_clean=False, phase_observation="sdlc-tdd")
        for changes in ({"current_phase": "sdlc-evaluate"}, {"status": "blocked"}):
            try:
                private_json(current_path, {**current, **changes})
                with self.subTest(changes=changes), self.assertRaises(target.TargetError):
                    self.resolve(require_clean=False, phase_observation="sdlc-tdd")
            finally:
                private_json(current_path, current)
        document = integration / "README.md"
        before = document.read_bytes()
        try:
            document.write_text("Unrelated product edit\n")
            with self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation="sdlc-tdd")
        finally:
            document.write_bytes(before)
        wave = execution.wave_path(self.run, "FEAT-001", prepared["wave_id"])
        before = wave.read_bytes()
        try:
            private_json(wave, {**json.loads(before), "active_task_ids": ["TASK-001"]})
            with self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation="sdlc-tdd")
        finally:
            wave.write_bytes(before)
        self.resolve(require_clean=False, phase_observation="sdlc-tdd")

    def integrated_plan_failure_fixture(self):
        """Retire a real failed producer through classified, counted owner authority."""
        import workflow_validation as validation
        from workflow_state import read
        scripts = ROOT / "sdlc-classify-failure/scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        import repair_control
        from test_repair_control import failure_payload, localized_diagnosis

        bad = "import runpy; assert runpy.run_path('test_contract.py')['VALUE'] == 1"
        coordinator = self.admit_and_prepare(wave_check={
            "id": "nested-contract", "argv": ["{python}", "-B", "-c", bad],
            "execution_policy": {"observation_interval_seconds": 30, "deadline": None}, "environment_keys": [],
        })
        integration = Path(coordinator["integration_worktree"]) / "project-a"
        (integration / "test_contract.py").write_text("VALUE = 1\n")
        execution.seal_tdd_base(self.run, "FEAT-001", "Original test contract")
        assignment = execution.prepare_wave(self.run, "FEAT-001", "WAVE-001")[0]
        execution.arm_task(self.run, "FEAT-001", "WAVE-001", "TASK-001", assignment["assignment_digest"])
        execution.start_task(self.run, "FEAT-001", "WAVE-001", "TASK-001", assignment["assignment_digest"],
                             "fixture-TASK-001", Path(assignment["scope_cwd"]))
        fixture_finish(self.run, "FEAT-001", "WAVE-001", "TASK-001", "unchanged contract", "review passed",
                       "", summary="Existing contract", status="verified_no_change",
                       coordinator_identity="target-root")
        integrated = execution.integrate_wave(self.run, "FEAT-001", "WAVE-001")
        produced = validation.produce(self.run, "FEAT-001", "WAVE-001", session="target-root")
        self.assertEqual(produced["outcome"], "failed")
        receipt = read(Path(produced["receipt_path"]))
        payload = failure_payload(proposed="PLAN_DEFECT", commit=integrated["integration_head"],
                                  lifecycle="integrated_wave")
        payload["evidence_digests"]["evaluate"] = "sha256:" + validation.digest(receipt)
        event = repair_control.record_failure_event(self.run, payload)["event"]
        payload = localized_diagnosis(event)
        payload.update(result="plan_defect", bounded_repair_target="Frozen command source path only.",
                       affected_files=["plans/FEAT-001-v1.md.validation.json"])
        diagnosis = repair_control.record_diagnosis(self.run, payload)["diagnosis"]
        classification = repair_control.classify_failure(
            self.run, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
        attempt = repair_control.begin_remediation(
            self.run, "FEAT-001", classification["classification_id"], "localized",
            "Select the nested contract source.", "evidence/cwd-control.json")["attempt"]
        execution.fail_wave(self.run, "FEAT-001", "WAVE-001",
                            classification["classification_id"], attempt["dispatch_id"], "Nested check failed")
        return coordinator, integrated, receipt, diagnosis, classification, attempt, bad

    def integrated_plan_preparation_fixture(self):
        """Reach corrective preparation through real failure, review and replan owners."""
        import workflow_validation as validation
        from workflow_state import read

        coordinator, integrated, receipt, diagnosis, classification, attempt, bad = (
            self.integrated_plan_failure_fixture()
        )
        original = Path(coordinator["plan_path"])
        replacement = original.with_name("FEAT-001-v2.md")
        replacement.write_text(original.read_text().replace("Plan v1", "Plan v2") + f"""

### TASK-002

- Requirements: REQ-001
- Goal: Verify the unchanged contract with corrected source selection.
- Depends on: TASK-001
- Write claims: exact: project-a/src/a.py
- Conflict domains: code:a
- Validation: original contract
- Done criteria: unchanged contract passes
- Rollback or stop conditions: stop if criteria change
- Diagnosis: {diagnosis['diagnosis_id']}
- Regression oracle: {diagnosis['regression_oracle']}
""")
        replacement.chmod(0o600)
        replacement.with_suffix(".md.lock").write_text("locked\n")
        replacement.with_suffix(".md.lock").chmod(0o600)
        previous = read(validation.plan_path(original))
        revised = json.loads(json.dumps(previous))
        revised["wave_checks"][0]["argv"][-1] = bad.replace("'test_contract.py'", "'project-a/test_contract.py'")
        revised["task_checks"]["TASK-002"] = revised["wave_checks"]
        private_json(validation.plan_path(replacement), revised)
        impact_receipt, _ = execution.verify_current_objective_impact(self.run, self.project)
        review = {
            "schema": "workflow/validation-plan-review-v1",
            "classification_id": classification["classification_id"], "dispatch_id": attempt["dispatch_id"],
            "failed_receipt_sha256": validation.digest(receipt),
            "prior_validation_plan_sha256": validation.digest(previous),
            "replacement_validation_plan_sha256": validation.digest(revised),
            "replacement_plan_sha256": hashlib.sha256(replacement.read_bytes()).hexdigest(),
            "objective_sha256": self.startup_observation["objective_sha256"],
            **{key: impact_receipt[key] for key in ("requirements_sha256", "design_sha256")},
            "criteria_unchanged": True, "source_read_only": True,
            "summary": "Only select the nested source; preserve the original assertion and product bytes.",
        }
        private_json(replacement.with_suffix(".md.validation-review.json"), review)
        fixture_replan_future(self.run, "FEAT-001", replacement, 1, session="target-root")
        current = read(self.run / "current-state.json")
        private_json(self.run / "current-state.json", {**current, "current_phase": "execution_prepared"})
        return integrated, review

    def test_integrated_failure_classifier_observation_preserves_owner_state(self):
        _, integrated, *_ = self.integrated_plan_failure_fixture()
        current_path = self.run / "current-state.json"
        private_json(current_path, {**json.loads(current_path.read_text()),
                                    "current_phase": "sdlc-classify-failure"})
        before = {str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*") if p.is_file()}
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "independent-observer"}):
            objective, basis = lifecycle.phase_identity(self.state, "sdlc-classify-failure")
            selected = self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        self.assertEqual(selected["head"], integrated["integration_head"])
        self.assertEqual(selected["basis_sha256"], basis)
        self.assertEqual(objective, self.startup_observation["objective_sha256"])
        self.assertEqual({str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*")
                          if p.is_file()}, before)
        self.assertEqual(self.record_observed_phase("sdlc-classify-failure")["status"], "PASS")
        with self.assertRaisesRegex(target.TargetError, "stable pre-promotion"):
            self.resolve(require_clean=False)
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.run_owned_compose(self.state, ["build", "web"])
            command.assert_not_called()

    def interposed_integrated_failure_fixture(self):
        _, integrated, _, _, parent, attempt, _ = self.integrated_plan_failure_fixture()
        import repair_control
        from test_repair_control import failure_payload

        payload = failure_payload(
            proposed="VALIDATION_DEFECT", commit=integrated["integration_head"],
            lifecycle="integrated_wave", component="private plan author",
            operation="import validator", error_class="ImportError",
            source_boundary="authoring helper API",
            independent="Authoring import fails before a replacement plan is written.",
        )
        payload["phase"] = "sdlc-create-plan"
        event = repair_control.record_failure_event(self.run, payload)["event"]
        child = repair_control.classify_failure(self.run, "FEAT-001", event["event_id"])["classification"]
        repair_control.begin_remediation(
            self.run, "FEAT-001", child["classification_id"], "localized",
            "Use the existing validator export.", "evidence/import-failure.json",
        )
        current = self.run / "current-state.json"
        private_json(current, {**json.loads(current.read_text()),
                               "current_phase": "sdlc-classify-failure"})
        return integrated, parent, attempt

    def test_interposed_integrated_failure_classifier_observation_is_read_only(self):
        integrated, parent, attempt = self.interposed_integrated_failure_fixture()
        import repair_control

        before = {str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*") if p.is_file()}
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "independent-observer"}):
            selected = self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        self.assertEqual(selected["head"], integrated["integration_head"])
        self.assertEqual({str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*")
                          if p.is_file()}, before)
        self.assertEqual(self.record_observed_phase("sdlc-classify-failure")["status"], "PASS")
        with self.assertRaises(repair_control.RepairControlError):
            repair_control.integrated_wave_authority(
                self.run, "FEAT-001", parent["classification_id"], attempt["dispatch_id"])
        with self.assertRaises(target.TargetError):
            self.resolve(require_clean=False)
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.run_owned_compose(self.state, ["build", "web"])
            command.assert_not_called()

    def test_integrated_failure_classifier_rejects_changed_authority_and_live_writers(self):
        self.integrated_plan_failure_fixture()
        current_path = self.run / "current-state.json"
        private_json(current_path, {**json.loads(current_path.read_text()),
                                    "current_phase": "sdlc-classify-failure"})
        coordinator_path = execution.coordinator_path(self.run, "FEAT-001")
        wave_path = execution.wave_path(self.run, "FEAT-001", "WAVE-001")
        control_path = self.run / "repairs/FEAT-001/repair-control.json"
        operations = self.run / "execution/FEAT-001/validation/operations"
        operation_path = next(operations.glob("*.json"))
        for path, changes in (
            (current_path, {"current_phase": "sdlc-evaluate"}),
            (current_path, {"status": "blocked"}),
            (coordinator_path, {"active_wave": "WAVE-001"}),
            (wave_path, {"active_task_ids": ["TASK-001"]}),
            (control_path, {"current_classification_id": "0" * 64}),
            (operation_path, {"status": "running"}),
        ):
            before = path.read_bytes()
            try:
                private_json(path, {**json.loads(before), **changes})
                with self.subTest(path=path.name, changes=changes), self.assertRaises(target.TargetError):
                    self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
            finally:
                path.write_bytes(before)
        wave = json.loads(wave_path.read_text())
        receipt = self.run / "execution/FEAT-001/validation/receipts" / (
            wave["combined_failure"]["validation_failure"]["receipt_sha256"] + ".json"
        )
        before = receipt.read_bytes()
        try:
            value = json.loads(before)
            value["outcomes"][0]["exit_code"] = 0
            private_json(receipt, value)
            with self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        finally:
            receipt.write_bytes(before)
        lease = self.home / "workflow-resources/retained-runtime.json"
        private_json(lease, {"run_dir": str(self.run), "status": "active"})
        try:
            with self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        finally:
            lease.unlink()
        integration = Path(json.loads(coordinator_path.read_text())["integration_worktree"])
        dirty = integration / "project-a/test_unsealed.py"
        dirty.write_text("VALUE = 2\n")
        try:
            with self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        finally:
            dirty.unlink()
        self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")

    def test_interposed_classifier_still_requires_quiescence_and_clean_target(self):
        self.interposed_integrated_failure_fixture()
        coordinator = execution.coordinator_path(self.run, "FEAT-001")
        operation = next((self.run / "execution/FEAT-001/validation/operations").glob("*.json"))
        for path, changes in ((coordinator, {"active_wave": "WAVE-001"}),
                              (operation, {"status": "running"})):
            before = path.read_bytes()
            try:
                private_json(path, {**json.loads(before), **changes})
                with self.subTest(path=path.name), self.assertRaises(target.TargetError):
                    self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
            finally:
                path.write_bytes(before)
        lease = self.home / "workflow-resources/retained-runtime.json"
        private_json(lease, {"run_dir": str(self.run), "status": "active"})
        try:
            with self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        finally:
            lease.unlink()
        integration = Path(json.loads(coordinator.read_text())["integration_worktree"])
        dirty = integration / "project-a/unsealed.py"
        dirty.write_text("VALUE = 2\n")
        try:
            with self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        finally:
            dirty.unlink()
        self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")

    def test_corrective_preparation_observation_preserves_reviewed_replan(self):
        integrated, _ = self.integrated_plan_preparation_fixture()
        before = {str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*") if p.is_file()}
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "independent-observer"}):
            objective, basis = lifecycle.phase_identity(self.state, "sdlc-prepare-execution")
            selected = self.resolve(require_clean=False, phase_observation="sdlc-prepare-execution")
        self.assertEqual(selected["head"], integrated["integration_head"])
        self.assertEqual(selected["basis_sha256"], basis)
        self.assertEqual(objective, self.startup_observation["objective_sha256"])
        self.assertEqual({str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*")
                          if p.is_file()}, before)
        entry = self.record_observed_phase("sdlc-prepare-execution")
        self.assertEqual(entry["status"], "PASS")
        self.assertEqual(json.loads(execution.coordinator_path(self.run, "FEAT-001").read_text())["status"],
                         "repair_required")
        with self.assertRaisesRegex(target.TargetError, "stable pre-promotion"):
            self.resolve(require_clean=False)
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.run_owned_compose(self.state, ["build", "web"])
            command.assert_not_called()

    def test_corrective_preparation_rejects_incomplete_or_changed_owner_proofs(self):
        _, review = self.integrated_plan_preparation_fixture()
        self.resolve(require_clean=False, phase_observation="sdlc-prepare-execution")
        current_path = self.run / "current-state.json"
        coordinator_path = execution.coordinator_path(self.run, "FEAT-001")
        future_path = execution.task_path(self.run, "FEAT-001", "WAVE-002", "TASK-002")
        for path, changes in (
            (current_path, {"current_phase": "sdlc-evaluate"}),
            (current_path, {"status": "blocked"}),
            (coordinator_path, {"active_wave": "WAVE-002"}),
            (future_path, {"status": "running"}),
        ):
            before = path.read_bytes()
            try:
                private_json(path, {**json.loads(before), **changes})
                with self.subTest(path=path.name, changes=changes), self.assertRaises(target.TargetError):
                    self.resolve(require_clean=False, phase_observation="sdlc-prepare-execution")
            finally:
                path.write_bytes(before)
        journal = execution.journal_path(self.run, "FEAT-001", "coordinator")
        before = journal.read_bytes()
        try:
            rows = [json.loads(line) for line in before.splitlines()]
            rows.pop()
            journal.write_text("".join(json.dumps(row) + "\n" for row in rows))
            with self.assertRaisesRegex(target.TargetError, "completed owner replan"):
                self.resolve(require_clean=False, phase_observation="sdlc-prepare-execution")
        finally:
            journal.write_bytes(before)
        from workflow_validation import digest
        archive = self.run / "execution/FEAT-001/validation/revisions" / (digest(review) + ".json")
        before = archive.read_bytes()
        try:
            private_json(archive, {**review, "source_read_only": False})
            with self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation="sdlc-prepare-execution")
        finally:
            archive.write_bytes(before)
        coordinator = json.loads(coordinator_path.read_text())
        document = Path(coordinator["integration_worktree"]) / "project-a/README.md"
        before = document.read_bytes()
        try:
            document.write_text("Unsealed product change\n")
            with self.assertRaisesRegex(target.TargetError, "cleanliness"):
                self.resolve(require_clean=False, phase_observation="sdlc-prepare-execution")
        finally:
            document.write_bytes(before)
        self.resolve(require_clean=False, phase_observation="sdlc-prepare-execution")

    def test_corrective_tdd_observation_preserves_reviewed_replan_and_sealed_tests(self):
        integrated, _ = self.integrated_plan_preparation_fixture()
        self.record_observed_phase("sdlc-prepare-execution")
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        for checkpoint in ("sdlc-tdd", "tests_red", "tests_ready"):
            private_json(current_path, {**current, "current_phase": checkpoint})
            before = {str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*")
                      if p.is_file()}
            with self.subTest(checkpoint=checkpoint), mock.patch.dict(
                os.environ, {"CODEX_THREAD_ID": "independent-observer"}
            ):
                objective, basis = lifecycle.phase_identity(self.state, "sdlc-tdd")
                selected = self.resolve(require_clean=False, phase_observation="sdlc-tdd")
                self.assertEqual(selected["head"], integrated["integration_head"])
                self.assertEqual(selected["basis_sha256"], basis)
                self.assertEqual(objective, self.startup_observation["objective_sha256"])
                self.assertEqual({str(p): p.read_bytes() for p in Path(self.state["run_root"]).rglob("*")
                                  if p.is_file()}, before)
        self.assertEqual(self.record_observed_phase("sdlc-tdd")["status"], "PASS")
        self.assertEqual(json.loads(execution.coordinator_path(self.run, "FEAT-001").read_text())["status"],
                         "repair_required")
        with self.assertRaisesRegex(target.TargetError, "stable pre-promotion"):
            self.resolve(require_clean=False)
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.run_owned_compose(self.state, ["build", "web"])
            command.assert_not_called()

    def test_corrective_tdd_observation_rejects_dirty_or_changed_owner_proofs(self):
        _, review = self.integrated_plan_preparation_fixture()
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        private_json(current_path, {**current, "current_phase": "tests_ready"})
        coordinator_path = execution.coordinator_path(self.run, "FEAT-001")
        future_path = execution.task_path(self.run, "FEAT-001", "WAVE-002", "TASK-002")
        for path, changes in (
            (current_path, {"current_phase": "execution_prepared"}),
            (current_path, {"status": "blocked"}),
            (coordinator_path, {"active_wave": "WAVE-002"}),
            (future_path, {"status": "running"}),
        ):
            before = path.read_bytes()
            try:
                private_json(path, {**json.loads(before), **changes})
                with self.subTest(path=path.name, changes=changes), self.assertRaises(target.TargetError):
                    self.resolve(require_clean=False, phase_observation="sdlc-tdd")
            finally:
                path.write_bytes(before)
        from workflow_validation import digest
        archive = self.run / "execution/FEAT-001/validation/revisions" / (digest(review) + ".json")
        before = archive.read_bytes()
        try:
            private_json(archive, {**review, "source_read_only": False})
            with self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation="sdlc-tdd")
        finally:
            archive.write_bytes(before)
        coordinator = json.loads(coordinator_path.read_text())
        test_file = Path(coordinator["integration_worktree"]) / "project-a/test_contract.py"
        before = test_file.read_bytes()
        try:
            test_file.write_text("raise AssertionError('unsealed test edit')\n")
            with self.assertRaisesRegex(target.TargetError, "cleanliness"):
                self.resolve(require_clean=False, phase_observation="sdlc-tdd")
        finally:
            test_file.write_bytes(before)
        self.resolve(require_clean=False, phase_observation="sdlc-tdd")

    def test_pending_design_observation_rejects_changed_checkpoint_and_proofs(self):
        prepared, _ = self.pending_design_fixture()
        directory = self.run / "execution/FEAT-001"
        current_path = self.run / "current-state.json"
        coordinator_path = directory / "coordinator.json"
        wave_path = directory / "waves" / (prepared["wave_id"] + ".json")
        task_path = execution.task_path(self.run, "FEAT-001", prepared["wave_id"], "TASK-001")
        prepare_path = directory / "design-revisions" / prepared["revision_id"] / "prepare.json"
        termination_path = Path(prepared["writers"][0]["termination_path"])
        proof_path = self.run / prepared["writers"][0]["proof_path"]
        for path, changes in (
            (current_path, {"current_phase": "sdlc-design"}),
            (current_path, {"status": "blocked"}),
            (coordinator_path, {"active_wave": prepared["wave_id"]}),
            (coordinator_path, {"design_revision_id": "0" * 64}),
            (wave_path, {"active_task_ids": ["TASK-001"]}),
            (wave_path, {"integrated_task_ids": ["TASK-001"]}),
            (wave_path, {"design_revision_id": "0" * 64}),
            (task_path, {"status": "running"}),
            (prepare_path, {"parent": self.base}),
            (termination_path, {"observer_session_hash": "0" * 64}),
            (proof_path, {"termination_sha256": "0" * 64}),
        ):
            original = path.read_bytes()
            try:
                private_json(path, {**json.loads(original), **changes})
                with self.subTest(path=path.name, changes=changes), self.assertRaises(target.TargetError):
                    self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
            finally:
                path.write_bytes(original)
        sealed = prepare_path.with_name("sealed.json")
        private_json(sealed, {})
        with self.assertRaises(target.TargetError):
            self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        sealed.unlink()
        self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")


    def unsealed_tdd_output_fixture(self, checkpoint):
        coordinator = self.admit_and_prepare()
        integration = Path(coordinator["integration_worktree"]) / "project-a"
        tests = integration / "test_contract.py"
        tests.write_text("def test_pending_behavior():\n    assert False\n")
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        private_json(current_path, {**current, "current_phase": checkpoint})
        return coordinator, integration, tests

    def assert_tdd_output_observed_without_sealing(self, checkpoint):
        coordinator, integration, tests = self.unsealed_tdd_output_fixture(checkpoint)
        current_path = self.run / "current-state.json"
        before = (tests.read_bytes(), current_path.read_bytes())
        phase = "sdlc-tdd"
        objective, basis = lifecycle.phase_identity(self.state, phase)
        relative = f"evidence/phases/{phase}.json"
        private_json(Path(self.state["run_root"]) / relative, {"execution_id": fixture_phase_execution(phase),
            "schema": lifecycle.PHASE_RESULT_SCHEMA,
            "phase": phase,
            "status": "PASS",
            "verification_id": self.state["verification_id"],
            "baseline_sha": self.base,
            "recorded_head": coordinator["integration_head"],
            "objective_sha256": objective,
            "basis_sha256": basis,
            "assertions": lifecycle.PHASE_REQUIRED_ASSERTIONS[phase],
        })
        self.state = lifecycle.record_phase(
            self.root, phase, "PASS", "Observed documented unsealed TDD output.", [relative]
        )
        self.assertEqual((tests.read_bytes(), current_path.read_bytes()), before)
        self.assertEqual(self.git("rev-parse", "HEAD", path=integration),
                         coordinator["integration_head"])
        entry = self.state["phases"][-1]
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry
        )
        self.assertEqual(self.state["runtime_observations"], [])
        execution.seal_tdd_base(self.run, "FEAT-001", "Seal observed TDD output")
        current = json.loads(current_path.read_text())
        private_json(current_path, {**current, "current_phase": "sdlc-implement-plan"})
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry
        )

    def test_tdd_red_output_observation_preserves_unsealed_tests(self):
        self.assert_tdd_output_observed_without_sealing("tests_red")

    def test_tdd_ready_output_observation_preserves_unsealed_tests(self):
        self.assert_tdd_output_observed_without_sealing("tests_ready")

    def test_tdd_output_observation_never_admits_runtime_or_acceptance(self):
        self.unsealed_tdd_output_fixture("tests_red")
        self.resolve(require_clean=False, phase_observation="sdlc-tdd")
        with self.assertRaisesRegex(target.TargetError, "cleanliness"):
            self.resolve(require_clean=True, phase_observation="sdlc-tdd")
        with self.assertRaisesRegex(target.TargetError, "cleanliness"):
            self.resolve(require_clean=False)
        for arguments in (["build", "web"], ["stop", "web", "db"],
                          ["up", "--force-recreate", "--detach", "--wait", "web", "db"],
                          ["exec", "-T", "web", "python", "test_contract.py"]):
            with self.subTest(arguments=arguments), mock.patch.object(lifecycle, "command") as command:
                with self.assertRaisesRegex(lifecycle.LifecycleError, "cleanliness"):
                    lifecycle.run_owned_compose(self.state, arguments)
                command.assert_not_called()
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaisesRegex(lifecycle.LifecycleError, "admission_failure; target.admitted"):
                lifecycle.record_runtime(self.root, web_path="/", health_path="/healthz")
            command.assert_not_called()
        _, recorded = lifecycle.load_active(self.root)
        self.assertEqual(recorded["resources"], self.state["resources"])
        self.assertEqual(recorded["endpoints"], self.state["endpoints"])
        self.assertEqual(recorded["runtime_observations"][-1]["category"], "admission_failure")

    def test_tdd_output_observation_rejects_wrong_checkpoint_and_identity(self):
        _, integration, _ = self.unsealed_tdd_output_fixture("tests_red")
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        for phase, status in (("sdlc-evaluate", "running"), ("tests_red", "blocked"),
                              ("tests_already_green", "running")):
            with self.subTest(phase=phase, status=status):
                private_json(current_path, {**current, "current_phase": phase, "status": status})
                with self.assertRaises(target.TargetError):
                    self.resolve(require_clean=False, phase_observation="sdlc-tdd")
        private_json(current_path, current)
        for purpose in (True, "unknown", ["sdlc-tdd"]):
            with self.subTest(purpose=purpose), self.assertRaises(target.TargetError):
                self.resolve(require_clean=False, phase_observation=purpose)
        with self.assertRaises(target.TargetError):
            self.resolve(require_clean=False, phase_observation="sdlc-tdd",
                         worker_task="TASK-001", assignment_digest="a" * 64)
        self.git("commit", "--allow-empty", "-m", "Unregistered descendant", path=integration)
        with self.assertRaises(target.TargetError):
            self.resolve(require_clean=False, phase_observation="sdlc-tdd")

    def test_classifier_observation_preserves_unsealed_documentation(self):
        coordinator, integration, document = self.unsealed_classifier_fixture()
        before = document.read_bytes()
        phase = "sdlc-classify-failure"
        objective, basis = lifecycle.phase_identity(self.state, phase)
        selected = lifecycle.execution_target(
            self.state, require_clean=False, phase_observation="sdlc-classify-failure"
        )
        relative = f"evidence/phases/{phase}.json"
        private_json(Path(self.state["run_root"]) / relative, {"execution_id": fixture_phase_execution(phase),
            "schema": lifecycle.PHASE_RESULT_SCHEMA,
            "phase": phase,
            "status": "PASS",
            "verification_id": self.state["verification_id"],
            "baseline_sha": self.base,
            "recorded_head": selected["head"],
            "objective_sha256": objective,
            "basis_sha256": basis,
            "assertions": lifecycle.PHASE_REQUIRED_ASSERTIONS[phase],
        })
        self.state = lifecycle.record_phase(
            self.root, phase, "PASS", "Classifier observed unsealed documentation.", [relative]
        )
        self.assertEqual(document.read_bytes(), before)
        self.assertEqual(self.git("rev-parse", "HEAD", path=integration),
                         coordinator["integration_head"])
        self.assertEqual(json.loads((self.run / "current-state.json").read_text())["current_phase"],
                         phase)
        entry = self.state["phases"][-1]
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry
        )
        archived = Path(self.state["run_root"]) / entry["evidence"][0]
        archived.write_text(archived.read_text() + " ")
        with self.assertRaisesRegex(lifecycle.LifecycleError, "Immutable phase attempt changed"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry
            )

    def test_classifier_observation_never_admits_runtime_or_acceptance(self):
        self.unsealed_classifier_fixture()
        self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        with self.assertRaisesRegex(target.TargetError, "cleanliness"):
            self.resolve(require_clean=True, phase_observation="sdlc-classify-failure")
        with self.assertRaisesRegex(target.TargetError, "cleanliness"):
            self.resolve(require_clean=False)
        for arguments in (["build", "web"], ["stop", "web", "db"],
                          ["up", "--force-recreate", "--detach", "--wait", "web", "db"],
                          ["exec", "-T", "web", "python", "manage.py", "check"]):
            with self.subTest(arguments=arguments), mock.patch.object(lifecycle, "command") as command:
                with self.assertRaisesRegex(lifecycle.LifecycleError, "cleanliness"):
                    lifecycle.run_owned_compose(self.state, arguments)
                command.assert_not_called()
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaisesRegex(lifecycle.LifecycleError, "admission_failure; target.admitted"):
                lifecycle.record_runtime(self.root, web_path="/", health_path="/healthz")
            command.assert_not_called()
        _, recorded = lifecycle.load_active(self.root)
        self.assertEqual(recorded["resources"], self.state["resources"])
        self.assertEqual(recorded["endpoints"], self.state["endpoints"])
        self.assertEqual(recorded["runtime_observations"][-1]["outcome"], "FAIL")
        self.assertEqual(recorded["runtime_observations"][-1]["category"], "admission_failure")

    def test_classifier_observation_rejects_wrong_phase_status_and_worker(self):
        self.unsealed_classifier_fixture()
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        for phase, status in (("sdlc-evaluate", "running"), ("sdlc-classify-failure", "blocked")):
            with self.subTest(phase=phase, status=status):
                private_json(current_path, {**current, "current_phase": phase, "status": status})
                with self.assertRaises(target.TargetError):
                    self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")
        private_json(current_path, current)
        with self.assertRaises(target.TargetError):
            self.resolve(require_clean=False, phase_observation="sdlc-classify-failure",
                         worker_task="TASK-001", assignment_digest="a" * 64)
        with self.assertRaises(target.TargetError):
            self.resolve(require_clean=False, phase_observation="yes")

    def test_classifier_observation_rejects_changed_registered_head(self):
        _, integration, _ = self.unsealed_classifier_fixture()
        self.git("commit", "--allow-empty", "-m", "Unregistered descendant", path=integration)
        with self.assertRaises(target.TargetError):
            self.resolve(require_clean=False, phase_observation="sdlc-classify-failure")

    def admit_phase_then_reconcile_delivery(self, *, material=False):
        """Real owner publication/settlement; no fabricated execution basis."""
        coordinator = self.admit_and_prepare()
        integration = Path(coordinator["integration_worktree"]) / "project-a"
        phase = "sdlc-prepare-execution"
        prior_basis = self.resolve()["basis_sha256"]
        relative = f"evidence/phases/{phase}.json"
        private_json(Path(self.state["run_root"]) / relative, {"execution_id": fixture_phase_execution(phase),
            "schema": lifecycle.PHASE_RESULT_SCHEMA, "phase": phase, "status": "PASS",
            "verification_id": self.state["verification_id"], "baseline_sha": self.base,
            "recorded_head": coordinator["integration_head"],
            "objective_sha256": self.startup_observation["objective_sha256"],
            "basis_sha256": prior_basis, "assertions": lifecycle.PHASE_REQUIRED_ASSERTIONS[phase],
        })
        self.state = lifecycle.record_phase(self.root, phase, "PASS", "Offline preparation fixture.", [relative])
        entry = self.state["phases"][-1]
        requirements = (integration / "docs/requirements.md").read_bytes()
        design = (integration / "docs/design.md").read_bytes()
        publish_spec_pair(
            integration, requirements_candidate=requirements,
            design_candidate=design.replace(b"delivery=not-started", b"delivery=implemented").replace(
                b"Not implemented yet.", b"Offline fixture delivery evidence."),
            expected_git_head=coordinator["integration_head"],
            expected_requirements_sha256=hashlib.sha256(requirements).hexdigest(),
            expected_design_sha256=hashlib.sha256(design).hexdigest(),
            expected_objective_sha256=self.startup_observation["objective_sha256"],
            expected_basis_sha256=prior_basis, operation_id="delivery-reconciliation",
        )
        claim = json.loads(json.dumps(self.claim))
        if not material:
            claim.update(declared_effects=[], declared_plan_action="retain_plan")
            for row in claim["dispositions"]:
                row.update(disposition="existing_contract", effects=[])
        refinement.settle(self.run, claim, execution_id="FEAT-001")
        fixture_replan_future(self.run, "FEAT-001", Path(coordinator["plan_path"]), 1, session="target-root")
        current = json.loads((self.run / "current-state.json").read_text())
        private_json(self.run / "current-state.json", {**current, "current_phase": "sdlc-update-documents"})
        self.assertNotEqual(prior_basis, self.resolve(require_clean=False)["basis_sha256"])
        return phase, entry, prior_basis, coordinator

    def test_admitted_history_survives_owner_delivery_settlement(self):
        phase, entry, _, _ = self.admit_phase_then_reconcile_delivery()
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry,
        )
        # The same old bytes cannot be submitted as a new phase result.
        with self.assertRaisesRegex(lifecycle.LifecycleError, "basis is stale"):
            lifecycle.validate_phase_pass_artifact(self.state, phase, entry["evidence"])

    def test_historical_basis_requires_latest_admitted_receipt(self):
        phase, entry, _, _ = self.admit_phase_then_reconcile_delivery()
        self.state["phases"].remove(entry)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "latest admitted"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_historical_basis_rejects_material_impact(self):
        phase, entry, _, _ = self.admit_phase_then_reconcile_delivery(material=True)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "succession is missing or material"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_historical_basis_rejects_material_intermediate_settlement(self):
        phase, entry, _, coordinator = self.admit_phase_then_reconcile_delivery(material=True)
        claim = json.loads(json.dumps(self.claim))
        claim.update(declared_effects=[], declared_plan_action="retain_plan")
        for row in claim["dispositions"]:
            row.update(disposition="existing_contract", effects=[])
        refinement.settle(self.run, claim, execution_id="FEAT-001")
        fixture_replan_future(self.run, "FEAT-001", Path(coordinator["plan_path"]), 1, session="target-root")
        with self.assertRaisesRegex(lifecycle.LifecycleError, "succession is missing or material"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_historical_basis_rejects_changed_plan(self):
        phase, entry, _, coordinator = self.admit_phase_then_reconcile_delivery()
        old = Path(coordinator["plan_path"])
        new = self.run / "plans/FEAT-001-v2.md"
        new.write_text(old.read_text().replace("Plan v1", "Plan v2"))
        new.with_suffix(".md.lock").write_text("locked\n")
        fixture_replan_future(self.run, "FEAT-001", new, 1, session="target-root")
        with self.assertRaisesRegex(lifecycle.LifecycleError, "material identity"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def promoted_corrective_tdd(
        self, *, observe_before_seal=False, unchanged_seal=False,
        seal_message="Original test-only TDD", authoring_checkpoint=False,
    ):
        """Exercise the real execution owner from original TDD through replan/promotion."""
        coordinator = self.admit_and_prepare()
        integration = Path(coordinator["integration_worktree"]) / "project-a"
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        checkpoint = ("tests_ready" if unchanged_seal else "tests_red") if observe_before_seal else "sdlc-tdd"
        private_json(current_path, {**current, "current_phase": checkpoint})
        if not unchanged_seal:
            (integration / "test_original.py").write_text("assert True\n")
        if not observe_before_seal:
            execution.seal_tdd_base(self.run, "FEAT-001", seal_message)
        observed = self.resolve(require_clean=False, phase_observation="sdlc-tdd")
        phase = "sdlc-tdd"
        relative = f"evidence/phases/{phase}.json"
        private_json(Path(self.state["run_root"]) / relative, {"execution_id": fixture_phase_execution(phase),
            "schema": lifecycle.PHASE_RESULT_SCHEMA, "phase": phase, "status": "PASS",
            "verification_id": self.state["verification_id"], "baseline_sha": self.base,
            "recorded_head": observed["head"],
            "objective_sha256": self.startup_observation["objective_sha256"],
            "basis_sha256": observed["basis_sha256"],
            "assertions": lifecycle.PHASE_REQUIRED_ASSERTIONS[phase],
        })
        self.state = lifecycle.record_phase(self.root, phase, "PASS", "Original TDD observed.", [relative])
        entry = self.state["phases"][-1]
        if observe_before_seal:
            execution.seal_tdd_base(self.run, "FEAT-001", seal_message)

        def complete(wave, task, filename):
            assignment = execution.prepare_wave(self.run, "FEAT-001", wave)[0]
            execution.arm_task(self.run, "FEAT-001", wave, task, assignment["assignment_digest"])
            execution.start_task(self.run, "FEAT-001", wave, task, assignment["assignment_digest"],
                                 "fixture-" + task, Path(assignment["scope_cwd"]))
            worker = Path(assignment["scope_cwd"])
            (worker / "src").mkdir(exist_ok=True)
            (worker / "src" / filename).write_text("VALUE = 1\n")
            fixture_finish(self.run, "FEAT-001", wave, task, "fixture validation", "fixture review",
                           "Implement " + task, summary="fixture complete", coordinator_identity="target-root")
            execution.integrate_wave(self.run, "FEAT-001", wave)
            fixture_complete_wave(self.run, "FEAT-001", wave, "fixture validation", session='target-root')

        complete("WAVE-001", "TASK-001", "a.py")
        old = Path(coordinator["plan_path"])
        new = self.run / "plans/FEAT-001-v2.md"
        added = "### TASK-002" + PLAN.split("### TASK-002")[1].split("### TASK-003")[0]
        new.write_text(old.read_text().replace("Plan v1", "Plan v2")
                       + added.replace("- Depends on: none", "- Depends on: TASK-001"))
        new.chmod(0o600)
        new.with_suffix(".md.lock").write_text("locked\n")
        new.with_suffix(".md.lock").chmod(0o600)
        fixture_replan_future(self.run, "FEAT-001", new, 1, session="target-root")
        complete("WAVE-002", "TASK-002", "b.py")
        # Reproduce the live combination: corrective plan followed by a
        # delivery-only specification settlement before the final seal.
        requirements = (integration / "docs/requirements.md").read_bytes()
        design = (integration / "docs/design.md").read_bytes()
        publish_spec_pair(
            integration, requirements_candidate=requirements,
            design_candidate=design.replace(b"delivery=not-started", b"delivery=implemented"),
            expected_git_head=self.git("rev-parse", "HEAD", path=integration),
            expected_requirements_sha256=hashlib.sha256(requirements).hexdigest(),
            expected_design_sha256=hashlib.sha256(design).hexdigest(),
            expected_objective_sha256=self.startup_observation["objective_sha256"],
            expected_basis_sha256=self.resolve()["basis_sha256"], operation_id="corrective-delivery",
        )
        claim = json.loads(json.dumps(self.claim))
        claim.update(declared_effects=[], declared_plan_action="retain_plan")
        for row in claim["dispositions"]:
            row.update(disposition="existing_contract", effects=[])
        refinement.settle(self.run, claim, execution_id="FEAT-001")
        fixture_replan_future(self.run, "FEAT-001", new, 1, session="target-root")
        if authoring_checkpoint:
            from workflow_candidate import checkpoint
            from workflow_validation import produce
            candidate = checkpoint(self.run, "FEAT-001", "corrective-delivery",
                                   "Checkpoint canonical delivery", session="target-root")
            self.assertEqual(self.resolve()["head"], candidate["head"])
            self.assertEqual(produce(self.run, "FEAT-001", None, session="target-root")["outcome"], "passed")
        execution.seal_feature(self.run, "FEAT-001", "fixture validation", "Seal corrected fixture")
        promoted = execution.promote_feature(self.run, "FEAT-001", "fixture validation")
        self.state["git"]["promoted_sha"] = promoted["promoted_head"]
        private_json(current_path, {**current, "current_phase": "post-uat-documents"})
        return phase, entry, old, new

    def test_canonical_checkpoint_is_observable_before_and_after_promotion(self):
        self.promoted_corrective_tdd(observe_before_seal=True, authoring_checkpoint=True)
        self.assertEqual(self.resolve()["head"], self.state["git"]["promoted_sha"])

    def test_unsealed_original_tdd_history_survives_completed_corrective_replan(self):
        phase, entry, _, _ = self.promoted_corrective_tdd(observe_before_seal=True)
        path = Path(self.state["run_root"]) / entry["evidence"][0]
        original = path.read_bytes()
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry,
        )
        self.assertEqual(path.read_bytes(), original)

    def test_unsealed_tdd_accepts_full_seal_message_and_rejects_changed_body(self):
        phase, entry, _, _ = self.promoted_corrective_tdd(
            observe_before_seal=True,
            seal_message="Original test-only TDD\n\nDetailed seal intent",
        )
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry,
        )
        journal = execution.journal_path(self.run, "FEAT-001", "coordinator")
        rows = [json.loads(line) for line in journal.read_text().splitlines()]
        for row in rows:
            if row.get("event") == "tdd_seal_intent":
                row["message"] = row["message"].replace("Detailed seal intent", "Changed seal intent")
        journal.write_text("".join(json.dumps(row) + "\n" for row in rows))
        with self.assertRaisesRegex(lifecycle.LifecycleError, "original TDD seal"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_unsealed_tdd_accepts_git_whitespace_cleanup_and_preserves_comments(self):
        phase, entry, _, _ = self.promoted_corrective_tdd(
            observe_before_seal=True,
            seal_message="\nOriginal test-only TDD \t\n \t\n\nDetailed intent \t\n# Retained comment \t\n\n",
        )
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry,
        )

    def test_unsealed_tdd_rejects_changed_leading_indentation(self):
        phase, entry, _, _ = self.promoted_corrective_tdd(
            observe_before_seal=True,
            seal_message="  Original TDD café 日本語\n\n  Indented body\n# Retained comment",
        )
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry,
        )
        journal = execution.journal_path(self.run, "FEAT-001", "coordinator")
        rows = [json.loads(line) for line in journal.read_text().splitlines()]
        for row in rows:
            if row.get("event") == "tdd_seal_intent":
                row["message"] = row["message"].lstrip(" ")
        journal.write_text("".join(json.dumps(row) + "\n" for row in rows))
        with self.assertRaisesRegex(lifecycle.LifecycleError, "original TDD seal"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_unchanged_original_tdd_seal_survives_completed_corrective_replan(self):
        phase, entry, _, _ = self.promoted_corrective_tdd(
            observe_before_seal=True, unchanged_seal=True,
        )
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry,
        )

    def test_unsealed_original_tdd_rejects_changed_seal_lineage(self):
        phase, entry, _, _ = self.promoted_corrective_tdd(observe_before_seal=True)
        artifact = json.loads((Path(self.state["run_root"]) / entry["evidence"][0]).read_text())
        journal = execution.journal_path(self.run, "FEAT-001", "coordinator")
        original = journal.read_bytes()
        rows = [json.loads(line) for line in original.splitlines()]
        for case in ("missing_intent", "intent_base", "intent_message", "seal_head"):
            changed = json.loads(json.dumps(rows))
            if case == "missing_intent":
                changed = [row for row in changed if row.get("event") != "tdd_seal_intent"]
            else:
                for row in changed:
                    if row.get("event") == "tdd_seal_intent" and case == "intent_base":
                        row["base"] = self.base
                    if row.get("event") == "tdd_seal_intent" and case == "intent_message":
                        row["message"] = "Changed seal message"
                    if row.get("event") == "tdd_sealed" and case == "seal_head":
                        row["head"] = artifact["recorded_head"]
            journal.write_text("".join(json.dumps(row) + "\n" for row in changed))
            with self.subTest(case=case), self.assertRaisesRegex(lifecycle.LifecycleError, "original TDD seal"):
                lifecycle.validate_phase_pass_artifact(
                    self.state, phase, entry["evidence"], historical_entry=entry,
                )
            journal.write_bytes(original)
        with self.assertRaisesRegex(target.TargetError, "original TDD seal"):
            target.validate_historical_basis(
                self.state, artifact["basis_sha256"], agent="codex", phase=phase,
                recorded_head=self.base,
            )
        wave_path = execution.wave_path(self.run, "FEAT-001", "WAVE-001")
        original_wave = wave_path.read_bytes()
        wave = json.loads(original_wave)
        wave["base_head"] = self.base
        private_json(wave_path, wave)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "original TDD seal"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )
        wave_path.write_bytes(original_wave)
        assignment_path = execution.assignment_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        assignment = json.loads(assignment_path.read_text())
        assignment["base_head"] = self.base
        assignment.pop("assignment_digest")
        assignment["assignment_digest"] = execution.sha256_json(assignment)
        private_json(assignment_path, assignment)
        task_path = execution.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        task = json.loads(task_path.read_text())
        task["assignment_digest"] = assignment["assignment_digest"]
        private_json(task_path, task)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "TDD preserved task"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_original_tdd_history_survives_completed_corrective_replan(self):
        phase, entry, _, _ = self.promoted_corrective_tdd()
        path = Path(self.state["run_root"]) / entry["evidence"][0]
        original = path.read_bytes()
        lifecycle.validate_phase_pass_artifact(
            self.state, phase, entry["evidence"], historical_entry=entry,
        )
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "basis is stale"):
            lifecycle.validate_phase_pass_artifact(self.state, phase, entry["evidence"])

    def test_original_tdd_rejects_changed_executable_validation_plan(self):
        phase, entry, old, _ = self.promoted_corrective_tdd()
        path = old.with_suffix(old.suffix + ".validation.json")
        checks = json.loads(path.read_text())
        checks["wave_checks"][0]["argv"] = ["{python}", "-c", "raise SystemExit(0)"]
        private_json(path, checks)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "executable validation plan changed"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_original_tdd_rejects_changed_frozen_acceptance_policy(self):
        phase, entry, old, _ = self.promoted_corrective_tdd()
        path = old.with_suffix(old.suffix + ".acceptance.json")
        policy = json.loads(path.read_text())
        policy["tasks"]["TASK-001"]["criteria"][0]["reason"] = "changed historical criterion"
        private_json(path, policy)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "acceptance policy changed"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_original_tdd_replan_rejects_missing_completed_owner_transition(self):
        phase, entry, _, _ = self.promoted_corrective_tdd()
        journal = execution.journal_path(self.run, "FEAT-001", "coordinator")
        rows = [json.loads(line) for line in journal.read_text().splitlines()]
        journal.write_text("".join(json.dumps(row) + "\n" for row in rows
                                   if row.get("event") != "future_replanned"))
        with self.assertRaisesRegex(lifecycle.LifecycleError, "TDD replan succession"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_original_tdd_replan_rejects_changed_original_plan_bytes(self):
        phase, entry, old, _ = self.promoted_corrective_tdd()
        old.write_text(old.read_text() + "\nChanged historical plan\n")
        with self.assertRaisesRegex(lifecycle.LifecycleError, "TDD locked plan"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_original_tdd_replan_rejects_changed_preserved_task(self):
        phase, entry, _, _ = self.promoted_corrective_tdd()
        path = execution.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        value = json.loads(path.read_text())
        value["task"]["goal"] = "Changed original task"
        private_json(path, value)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "TDD preserved task"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_original_tdd_replan_rejects_changed_seal(self):
        phase, entry, _, _ = self.promoted_corrective_tdd()
        journal = execution.journal_path(self.run, "FEAT-001", "coordinator")
        rows = [json.loads(line) for line in journal.read_text().splitlines()]
        for row in rows:
            if row.get("event") == "tdd_sealed":
                row["head"] = self.base
        journal.write_text("".join(json.dumps(row) + "\n" for row in rows))
        with self.assertRaisesRegex(lifecycle.LifecycleError, "original TDD seal"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_original_tdd_replan_does_not_admit_old_acceptance_or_ambiguous_history(self):
        phase, entry, _, _ = self.promoted_corrective_tdd()
        artifact = json.loads((Path(self.state["run_root"]) / entry["evidence"][0]).read_text())
        with self.assertRaisesRegex(target.TargetError, "material identity"):
            target.validate_historical_basis(
                self.state, artifact["basis_sha256"], agent="codex", phase="sdlc-evaluate",
                recorded_head=artifact["recorded_head"],
            )
        journal = execution.journal_path(self.run, "FEAT-001", "coordinator")
        original = journal.read_bytes()
        rows = [json.loads(line) for line in original.splitlines()]
        for event in ("future_replan_intent", "future_replanned", "tdd_sealed"):
            with self.subTest(duplicate=event):
                duplicate = next(row for row in rows if row.get("event") == event)
                journal.write_bytes(original + json.dumps(duplicate).encode() + b"\n")
                with self.assertRaises(lifecycle.LifecycleError):
                    lifecycle.validate_phase_pass_artifact(
                        self.state, phase, entry["evidence"], historical_entry=entry,
                    )
                journal.write_bytes(original)

    def test_original_tdd_replan_rejects_changed_assignment(self):
        phase, entry, _, _ = self.promoted_corrective_tdd()
        path = execution.assignment_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        value = json.loads(path.read_text())
        value["basis_sha256"] = "a" * 64
        private_json(path, value)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "TDD preserved task"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_original_tdd_replan_rejects_resigned_foreign_assignment(self):
        phase, entry, _, _ = self.promoted_corrective_tdd()
        path = execution.assignment_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        value = json.loads(path.read_text())
        value["owner"] = "foreign-owner"
        value.pop("assignment_digest")
        value["assignment_digest"] = execution.sha256_json(value)
        private_json(path, value)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "TDD preserved task"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_historical_basis_rejects_changed_immutable_record(self):
        phase, entry, prior, _ = self.admit_phase_then_reconcile_delivery()
        path = self.run / "bases/FEAT-001" / (prior + ".json")
        value = json.loads(path.read_text())
        value["ownership"]["run_id"] = "foreign-run"
        private_json(path, value)
        with self.assertRaisesRegex(lifecycle.LifecycleError, "basis changed"):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_historical_basis_requires_impact_predecessor(self):
        phase, entry, prior, _ = self.admit_phase_then_reconcile_delivery()
        value = json.loads((self.run / "bases/FEAT-001" / (prior + ".json")).read_text())
        for path in (self.run / "objective-impact").glob("attempt-*.json"):
            if impact.canonical_digest(json.loads(path.read_text())) == value["impact_sha256"]:
                path.unlink()
                break
        with self.assertRaises(lifecycle.LifecycleError):
            lifecycle.validate_phase_pass_artifact(
                self.state, phase, entry["evidence"], historical_entry=entry,
            )

    def test_fresh_specs_admit_without_early_commit_and_target_real_integration(self):
        coordinator = self.admit_and_prepare()
        integration = Path(coordinator["integration_worktree"]) / "project-a"
        before = {
            str(p.relative_to(self.run)): p.read_bytes()
            for p in self.run.rglob("*")
            if p.is_file() and "worktrees" not in p.relative_to(self.run).parts
        }
        self.assertEqual(self.resolve()["path"], str(integration))
        self.assertEqual(
            before,
            {
                str(p.relative_to(self.run)): p.read_bytes()
                for p in self.run.rglob("*")
                if p.is_file() and "worktrees" not in p.relative_to(self.run).parts
            },
        )
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        (integration / "test_contract.py").write_text("assert True\n")
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaisesRegex(lifecycle.LifecycleError, "cleanliness"):
                lifecycle.run_owned_compose(
                    self.state, ["exec", "-T", "web", "python", "test_contract.py"]
                )
            command.assert_not_called()
        private_json(current_path, {**current, "current_phase": "sdlc-tdd"})
        with mock.patch.object(
            lifecycle,
            "command",
            return_value=mock.Mock(returncode=0, stdout="", stderr=""),
        ) as command:
            lifecycle.run_owned_compose(
                self.state, ["exec", "-T", "web", "python", "test_contract.py"]
            )
        self.assertIn(str(integration), command.call_args.args[0])
        with self.assertRaises(target.TargetError):
            self.resolve()
        self.assertEqual(
            self.resolve(require_clean=False)["head"], coordinator["integration_head"]
        )
        sealed = execution.seal_tdd_base(
            self.run, "FEAT-001", "Record test-first contract"
        )
        self.assertNotEqual(sealed["integration_head"], self.git("rev-parse", "HEAD"))
        self.assertEqual(self.resolve()["head"], sealed["integration_head"])
        phase = "sdlc-implement-plan"
        relative = f"evidence/phases/{phase}.json"
        private_json(
            Path(self.state["run_root"]) / relative,
            {"execution_id": fixture_phase_execution(phase),
                "schema": lifecycle.PHASE_RESULT_SCHEMA,
                "phase": phase,
                "status": "PASS",
                "verification_id": self.state["verification_id"],
                "baseline_sha": self.state["git"]["baseline_sha"],
                "recorded_head": sealed["integration_head"],
                "objective_sha256": self.startup_observation["objective_sha256"],
                "basis_sha256": self.resolve()["basis_sha256"],
                "assertions": lifecycle.PHASE_REQUIRED_ASSERTIONS[phase],
            },
        )
        lifecycle.validate_phase_pass_artifact(self.state, phase, [relative])
        with mock.patch.object(
            lifecycle,
            "command",
            return_value=mock.Mock(returncode=0, stdout="", stderr=""),
        ) as command:
            lifecycle.run_owned_compose(self.state, ["up", "--force-recreate", "--detach", "--wait", "web", "db"])
        argv = command.call_args.args[0]
        self.assertEqual(argv[argv.index("--project-directory") + 1], str(integration))
        self.git(
            "commit",
            "--allow-empty",
            "-qm",
            "Unexpected integration writer",
            path=integration,
        )
        with self.assertRaisesRegex(target.TargetError, "Owned workflow execution target is unavailable or invalid"):
            self.resolve()

    def test_completed_execution_targets_exact_promoted_checkout(self):
        coordinator = self.admit_and_prepare()
        execution.seal_tdd_base(self.run, "FEAT-001", "Test fixture TDD boundary")
        assignment = execution.prepare_wave(self.run, "FEAT-001", "WAVE-001")[0]
        execution.arm_task(
            self.run,
            "FEAT-001",
            "WAVE-001",
            "TASK-001",
            assignment["assignment_digest"],
        )
        execution.start_task(
            self.run,
            "FEAT-001",
            "WAVE-001",
            "TASK-001",
            assignment["assignment_digest"],
            "unit-fixture-worker",
            Path(assignment["scope_cwd"]),
        )
        worker = Path(assignment["scope_cwd"])
        (worker / "src").mkdir()
        (worker / "src/a.py").write_text("VALUE = 1\n")
        fixture_finish(
            self.run,
            "FEAT-001",
            "WAVE-001",
            "TASK-001",
            "fixture validation",
            "fixture review",
            "Implement fixture",
            summary="fixture complete",
            coordinator_identity="target-root",
        )
        execution.integrate_wave(self.run, "FEAT-001", "WAVE-001")
        fixture_complete_wave(self.run, "FEAT-001", "WAVE-001", "fixture validation", session='target-root')
        execution.seal_feature(
            self.run, "FEAT-001", "fixture validation", "Seal fixture"
        )
        promoted = execution.promote_feature(self.run, "FEAT-001", "fixture validation")
        self.assertFalse(Path(coordinator["integration_worktree"]).exists())
        self.assertEqual(self.resolve()["path"], str(self.project))
        self.assertEqual(self.resolve()["head"], promoted["promoted_head"])
        self.state["git"]["promoted_sha"] = promoted["promoted_head"]
        self.assertEqual(self.resolve()["path"], str(self.project))
        (self.project / "unsealed.txt").write_text("dirty")
        with self.assertRaises(target.TargetError):
            self.resolve(require_clean=False)

    def fresh_worker_compose(self, assignment, expected):
        """Exercise real lease validation without the suite's preloaded owners."""
        state_path = self.root / "fresh-worker-runtime.json"
        private_json(state_path, self.state)
        code = r'''
import json
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, sys.argv[1])
import three_tier_lifecycle as lifecycle
assert "workflow_execution" not in sys.modules
before = list(sys.path)
state = json.loads(Path(sys.argv[2]).read_text())
expected = sys.argv[4]
observed = []
original = lifecycle.command
def command(argv, **kwargs):
    if argv[0] != "docker":
        return original(argv, **kwargs)
    observed.append(argv)
    if expected == "command-error":
        raise RuntimeError("injected Docker boundary failure")
    return subprocess.CompletedProcess(argv, 0, "owned sentinel", "")
lifecycle.command = command
outcome = "pass"
try:
    lifecycle.run_owned_compose(state, ["up", "--force-recreate", "--detach", "--wait", "web", "db"],
        worker_task="TASK-001", assignment_digest=sys.argv[3])
except lifecycle.LifecycleError:
    outcome = "denied"
except RuntimeError as error:
    assert str(error) == "injected Docker boundary failure", str(error)
    outcome = "command-error"
assert outcome == expected, (outcome, expected)
assert len(observed) == (0 if expected == "denied" else 1), observed
assert sys.path == before, "workflow import scope leaked or removed another path"
print(outcome)
'''
        result = subprocess.run(
            [sys.executable, "-c", code, str(Path(__file__).parent), str(state_path),
             assignment["assignment_digest"], expected],
            cwd=self.root, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), expected)

    def test_counted_validation_recovery_admits_only_its_active_worker_runtime(self):
        from test_workflow_execution import GitLifecycleTests
        from workflow_publication import _basis
        from workflow_state import read
        import workflow_reconcile as reconcile

        coordinator = self.admit_and_prepare()
        execution.seal_tdd_base(self.run, "FEAT-001", "Validation recovery test base")
        assignment = execution.prepare_wave(self.run, "FEAT-001", "WAVE-001")[0]
        current_path = self.run / "current-state.json"
        current = read(current_path)
        integration = Path(coordinator["integration_worktree"]) / "project-a"
        fingerprints = {
            key: "sha256:" + hashlib.sha256((integration / "docs" / f"{key}.md").read_bytes()).hexdigest()
            for key in ("requirements", "design")
        }
        fingerprints.update(plan="sha256:" + coordinator["plan_digest"],
                            basis="sha256:" + _basis(self.run, "FEAT-001"))
        current.update(current_phase="sdlc-implement-plan",
                       fingerprint_ids=[key + ":" + value for key, value in fingerprints.items()])
        private_json(current_path, current)
        private_json(self.run / "checkpoints" / (current["checkpoint_id"] + ".json"), current)
        from test_workflow_fixture import phase_checkpoint
        phase_checkpoint(
            self.run,
            {"current_phase": "sdlc-implement-plan", "fingerprint_ids": current["fingerprint_ids"]},
            execution_id="FEAT-001", session="target-root",
        )
        worker = GitLifecycleTests()
        worker.run_dir, worker.session = self.run, "target-root"
        worker.result_start(assignment)
        worker.result_write(assignment)
        receipt, termination, _ = worker.result_ingest(assignment, "blocked")
        scripts = ROOT / "sdlc-classify-failure/scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        import repair_control
        from test_repair_control import failure_payload

        payload = failure_payload(proposed="VALIDATION_DEFECT")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        event = repair_control.capture_worker_failure(
            self.run, "FEAT-001", "WAVE-001", "TASK-001",
            read(receipt)["receipt_sha256"], payload)["event"]
        classification = repair_control.classify_failure(
            self.run, "FEAT-001", event["event_id"])["classification"]
        repair_control.begin_remediation(
            self.run, "FEAT-001", classification["classification_id"], "localized",
            "Correct the proven worker packaging defect.", "evidence/runtime-failure.json")
        native = "fresh-validation-runtime-worker"
        reconcile.authorize_recovery(
            self.run, "FEAT-001", "WAVE-001", "TASK-001", termination, "target-root",
            hashlib.sha256(native.encode()).hexdigest())
        execution.recover_task(
            self.run, "FEAT-001", "WAVE-001", "TASK-001", native,
            Path(assignment["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        private_json(current_path, {**read(current_path), "current_phase": "sdlc-validate-codes"})
        phase_checkpoint(self.run, {"current_phase": "sdlc-validate-codes"},
                         execution_id="FEAT-001", session="target-root")
        assignment_path = execution.assignment_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        resource = "sdlc-three-tier-" + self.state["verification_id"]
        resources.acquire(self.home, assignment_path, resource, native)
        identity = {"worker_task": "TASK-001", "assignment_digest": assignment["assignment_digest"]}
        before = {path: path.read_bytes() for path in (receipt, termination, current_path)}
        self.assertEqual(self.resolve(**identity)["path"], assignment["scope_cwd"])
        self.fresh_worker_compose(assignment, "pass")
        self.assertEqual(before, {path: path.read_bytes() for path in before})
        control_path = self.run / "repairs/FEAT-001/repair-control.json"
        control = read(control_path)
        private_json(control_path, {**control, "status": "completed"})
        self.fresh_worker_compose(assignment, "denied")
        private_json(control_path, control)
        resources.release(self.home, assignment_path, resource, native)
        self.fresh_worker_compose(assignment, "denied")

    def test_worker_runtime_is_bound_to_one_live_scoped_assignment(self):
        self.admit_and_prepare()
        execution.seal_tdd_base(self.run, "FEAT-001", "Test fixture TDD boundary")
        assignment = execution.prepare_wave(self.run, "FEAT-001", "WAVE-001")[0]
        identity = {
            "worker_task": "TASK-001",
            "assignment_digest": assignment["assignment_digest"],
        }
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        private_json(current_path, {**current, "current_phase": "sdlc-implement-plan"})
        with self.assertRaisesRegex(target.TargetError, "scope guard"):
            self.resolve(**identity)
        execution.arm_task(
            self.run, "FEAT-001", "WAVE-001", "TASK-001",
            assignment["assignment_digest"],
        )
        execution.start_task(
            self.run, "FEAT-001", "WAVE-001", "TASK-001",
            assignment["assignment_digest"], "runtime-fixture-worker",
            Path(assignment["scope_cwd"]),
        )
        worker = Path(assignment["scope_cwd"])
        (worker / "src").mkdir()
        (worker / "src/a.py").write_text("VALUE = 1\n")
        with self.assertRaises(target.TargetError):
            self.resolve(**identity)
        assignment_path = execution.assignment_path(self.run, 'FEAT-001', 'WAVE-001', 'TASK-001')
        resource = 'sdlc-three-tier-' + self.state['verification_id']
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.run_owned_compose(self.state, ["up", "--force-recreate", "--detach", "--wait", "web", "db"], **identity)
            command.assert_not_called()
        self.fresh_worker_compose(assignment, "denied")
        resources.acquire(self.home, assignment_path, resource, 'runtime-fixture-worker')
        self.assertEqual(os.environ['CODEX_THREAD_ID'], 'target-root')
        self.fresh_worker_compose(assignment, "pass")
        self.fresh_worker_compose(assignment, "command-error")
        with mock.patch.object(
            lifecycle, "command",
            return_value=mock.Mock(returncode=0, stdout="passed", stderr=""),
        ) as command:
            lifecycle.run_owned_compose(self.state, ["up", "--force-recreate", "--detach", "--wait", "web", "db"], **identity)
        from test_three_tier_runtime import InventoryFixture

        inventory = InventoryFixture()
        inventory.state = self.state
        for item in inventory.records.values():
            item.get("Config", item).get("Labels", {}).update(
                {
                    lifecycle.OWNERSHIP_LABEL: self.state["verification_id"],
                    lifecycle.COMPOSE_LABEL: self.state["compose_project"],
                }
            )
        with mock.patch.object(lifecycle, "command", side_effect=inventory.command):
            observed = lifecycle.record_runtime(
                self.root, web_path="/", health_path="/healthz", **identity
            )
        self.assertIsNone(observed["runtime_inventory"])
        self.assertEqual(observed["runtime_observations"][-1]["mode"], "development")
        self.assertEqual(observed["resources"], self.state["resources"])
        self.assertEqual(resources.verify(self.home, assignment_path, resource)['status'], 'active')
        argv = command.call_args.args[0]
        self.assertEqual(argv[argv.index("--project-directory") + 1], str(worker))
        self.assertNotEqual(self.resolve()["path"], str(worker))
        for invalid in (
            {"worker_task": "TASK-001"},
            {**identity, "assignment_digest": "0" * 64},
            {**identity, "worker_task": "../TASK-001"},
            {**identity, "worker_task": "TASK-002"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(target.TargetError):
                self.resolve(**invalid)
        for denied_phase in ("sdlc-uat-tests", "sdlc-validate-codes"):
            private_json(current_path, {**current, "current_phase": denied_phase})
            with self.assertRaises(target.TargetError):
                self.resolve(**identity)
        private_json(current_path, {**current, "current_phase": "sdlc-implement-plan"})
        # A lease permits this worker even when independent slots exist.
        assignment_path = execution.assignment_path(self.run, 'FEAT-001', 'WAVE-001', 'TASK-001')
        resource = 'sdlc-three-tier-' + self.state['verification_id']
        resources.acquire(self.home, assignment_path, resource, 'runtime-fixture-worker')
        self.assertEqual(self.resolve(**identity)['path'], str(worker))
        resources.release(self.home, assignment_path, resource, 'runtime-fixture-worker')
        with mock.patch.object(lifecycle, "command") as inspect:
            with self.assertRaisesRegex(lifecycle.LifecycleError, "admission_failure"):
                lifecycle.record_runtime(
                    self.root, web_path="/", health_path="/healthz", **identity
                )
            inspect.assert_not_called()
        (worker / "unclaimed.txt").write_text("outside claims\n")
        with mock.patch.object(lifecycle, "command") as command:
            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.run_owned_compose(self.state, ["up", "--force-recreate", "--detach", "--wait", "web", "db"], **identity)
            command.assert_not_called()
        (worker / "unclaimed.txt").unlink()
        self.git("commit", "--allow-empty", "-qm", "Unexpected worker commit", path=worker)
        with self.assertRaises(target.TargetError):
            self.resolve(**identity)

    def test_target_rejects_foreign_checkpoint_and_unregistered_worktree(self):
        coordinator = self.admit_and_prepare()
        current_path = self.run / "current-state.json"
        current = json.loads(current_path.read_text())
        private_json(current_path, {**current, "project_id": "foreign"})
        with self.assertRaises(target.TargetError):
            self.resolve()
        private_json(current_path, current)
        self.git("worktree", "unlock", coordinator["integration_worktree"])
        self.git("worktree", "remove", coordinator["integration_worktree"])
        with self.assertRaises(target.TargetError):
            self.resolve()


class StartupObservationTests(unittest.TestCase):
    """The outer observer and native coordinator are distinct real sessions."""

    def setUp(self):
        self.enterContext(isolated_git_configuration())
        temporary = self.enterContext(tempfile.TemporaryDirectory(dir=Path(tempfile.gettempdir()).resolve()))
        self.root = Path(temporary) / "verification"
        with (
            mock.patch.object(lifecycle, "require_command", side_effect=["29.0", "5.0", "git version 2.50"]),
            mock.patch.object(lifecycle, "detect_browser", return_value=("chrome", "Google Chrome")),
        ):
            self.state = lifecycle.prepare(self.root)
        self.repo = Path(self.state["project_root"])
        self.logical = Path(self.state["selected_project_root"])
        self.project = self.logical
        self.home = Path(self.state["private_root"]) / "codex-home"
        self.enterContext(mock.patch.dict(os.environ, {
            **lifecycle.owned_git_origin.environment(self.repo),
            "CODEX_HOME": str(self.home), "SKILLS_AGENT": "codex", "CODEX_THREAD_ID": "native-child",
        }))
        accepted = objectives.accept(self.project, self.home, "agentic-sdlc", "native-hq", {
            "outcome": "Build the disposable application", "scope": ["fixture project"],
            "constraints": [], "acceptance_criteria": ["observable behavior passes"], "clarifications": [],
            "provenance": {"kind": "direct_request", "source_sha256": "a" * 64},
        }, hq_session="native-hq")
        accepted = ThreeTierTargetTests.claim_fresh(self, accepted, "native-hq", "native-child")
        self.project = Path(accepted["project_root"])
        self.run = Path(accepted["run_dir"])

    def startup_artifact(self):
        initialize_phase.initialize(self.project)
        objective = json.loads((self.run / "objective.json").read_text())
        relative = "evidence/phases/sdlc-start.json"
        private_json(Path(self.state["run_root"]) / relative, {"execution_id": fixture_phase_execution("sdlc-start"),
            "schema": lifecycle.PHASE_RESULT_SCHEMA, "phase": "sdlc-start", "status": "PASS",
            "verification_id": self.state["verification_id"], "baseline_sha": self.state["git"]["baseline_sha"],
            "recorded_head": self.state["git"]["baseline_sha"],
            "objective_sha256": objective["revisions"][-1]["sha256"], "basis_sha256": None,
            "assertions": lifecycle.PHASE_REQUIRED_ASSERTIONS["sdlc-start"],
        })
        return relative

    def exited_native(self):
        import verification_workspace as workspace
        subprocess.run([
            sys.executable, "-B", "-c",
            "import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
            "import verification_workspace as w; w.register_native(Path(sys.argv[2]))",
            str(Path(workspace.__file__).parent), str(self.root),
        ], check=True, capture_output=True)

    def test_outer_observer_uses_explicit_native_selector_without_impersonation(self):
        relative = self.startup_artifact()
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "outer-verifier"}):
            state = lifecycle.record_phase(self.root, "sdlc-start", "PASS", "Native startup.", [relative],
                                           coordinator_session="native-child")
            self.assertEqual(os.environ["CODEX_THREAD_ID"], "outer-verifier")
        observed = target.validate_startup_receipt(state)
        self.assertEqual(observed["owner_session_hash"], objectives.session_hash("native-child"))
        self.assertNotIn("native_activation", state)

    def test_missing_or_foreign_startup_selector_fails_closed(self):
        relative = self.startup_artifact()
        for selector in (None, "outer-verifier"):
            with self.subTest(selector=selector), self.assertRaises(lifecycle.LifecycleError):
                lifecycle.record_phase(self.root, "sdlc-start", "PASS", "Native startup.", [relative],
                                       coordinator_session=selector)
        self.assertFalse((Path(self.state["run_root"]) / "evidence/workflow-startup.json").exists())

    def test_startup_rejects_uncommitted_product_writes_at_baseline_head(self):
        relative = self.startup_artifact()
        (self.project / "early-product.txt").write_text("product work before observation\n")
        with self.assertRaises(lifecycle.LifecycleError):
            lifecycle.record_phase(self.root, "sdlc-start", "PASS", "Native startup.", [relative],
                                   coordinator_session="native-child")

    def test_startup_selector_cannot_override_admitted_owner(self):
        relative = self.startup_artifact()
        lifecycle.record_phase(self.root, "sdlc-start", "PASS", "Native startup.", [relative],
                               coordinator_session="native-child")
        with self.assertRaisesRegex(lifecycle.LifecycleError, "only valid for initial"):
            lifecycle.record_phase(self.root, "sdlc-start", "PASS", "Override attempt.", [relative],
                                   coordinator_session="outer-verifier")

    def test_accepted_uninitialized_run_can_be_quiescent_without_startup_pass(self):
        import verification_workspace as workspace
        self.exited_native()
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "outer-verifier"}):
            with workspace.product_quiescence(self.root, lifecycle):
                pass
        _, state = lifecycle.load_active(self.root)
        self.assertNotIn("workflow_startup", state)
        self.assertEqual(state["phases"], [])
        self.assertFalse((self.run / "current-state.json").exists())

    def test_incomplete_startup_cleanup_rejects_missing_owner_record(self):
        import verification_workspace as workspace
        self.exited_native()
        (self.run.parent / "active.lock").unlink()
        with self.assertRaises(workspace.WorkspaceError):
            with workspace.product_quiescence(self.root, lifecycle):
                self.fail("missing ownership must block cleanup")

    def test_incomplete_startup_cleanup_keeps_writer_and_lease_gates(self):
        import verification_workspace as workspace
        self.exited_native()
        for owner, method in ((objectives, "_writers_quiescent"), (resources, "require_released")):
            with self.subTest(method=method), mock.patch.object(owner, method, side_effect=RuntimeError("still active")):
                with self.assertRaises(workspace.WorkspaceError):
                    with workspace.product_quiescence(self.root, lifecycle):
                        self.fail("active product ownership must block cleanup")


if __name__ == "__main__":
    unittest.main()
