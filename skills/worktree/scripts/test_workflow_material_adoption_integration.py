"""Real Git and normal owners; native archive/phase decisions are fixtures.

The historical archive and capacity observations are explicitly synthetic, with
genuine reader validation. The external job uses real GCM admission/supervision.
The independently qualified typed terminal reader alone is substituted for the
capture invocation. Completed peers use actual acceptance and delivery owners;
their native identities and termination observations remain synthetic.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import workflow_author_operations as author
import workflow_material_adoption as custody
from workflow_state import digest, read, write


class MaterialIntegrationTests(unittest.TestCase):
    def setUp(self):
        from test_workflow_fixture import fake_author_native
        fake_author_native(self)

    def artifact(self, name, value):
        path = self.run / "context/material-fixture" / name
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        raw = value if type(value) is bytes else (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()
        path.write_bytes(raw)
        path.chmod(0o600)
        return {"reference": path.relative_to(self.run).as_posix(), "sha256": hashlib.sha256(raw).hexdigest()}

    def reviewed(self, value):
        return {**value, "review": {"subject_sha256": digest(value),
            "rationale": "Synthetic fixture review binds exact original file batches and source-only material scope.",
            "limits": ["no-retrospective-birth-identity", "no-product-acceptance", "no-new-repair-authority", "no-host-wide-process-absence"]}}

    def fixture(self, *, managed=False, completed_peer=False):
        from test_workflow_spec_bootstrap import SdlcContractPreparationTests
        from test_workflow_fixture import prepare_execution, phase_checkpoint, cpu_observation
        from test_workflow_author_native import SESSION
        from workflow_capacity import policy, digest as policy_digest
        import workflow_factory as factory
        fixture = SdlcContractPreparationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        cpu = patch("workflow_capacity._cpu_sample", side_effect=lambda *args: cpu_observation())
        cpu.start()
        self.addCleanup(cpu.stop)
        fixture.session = SESSION
        self.env = patch.dict(os.environ, {"CODEX_THREAD_ID": SESSION})
        self.env.start()
        self.addCleanup(self.env.stop)
        if managed and not completed_peer:
            fixture.managed_project()
        if completed_peer:
            from test_workflow_execution import git
            git(fixture.repo, "switch", "-qc", "material-delivery-fixture")
            fixture.project = fixture.repo / "service"
        criteria = ["AC-001", "AC-002"] if completed_peer else ["AC-001"]
        contract = (json.dumps([{"id": value} for value in criteria]) + "\n").encode()
        phases = [{"id": "P1", "depends_on": [], "exit_criteria": criteria}]
        self.manifest = {"schema": "maintain-project-specs/source-bundle-v2", "conflicts": [],
            "planning": {"mode": "derived", "sources": ["docs/contracts/contract.json"],
                         "rationale": "One fixture milestone", "phases": phases},
            "sources": [{"path": "docs/contracts/contract.json", "sha256": hashlib.sha256(contract).hexdigest(),
                         "authority": "normative", "role": "contract", "ids": criteria, "references": [], "id_field": "id"}],
            "coverage": [{"source_id": value, "kind": "acceptance", "disposition": "required",
                          "requirements": ["REQ-001"], "features": ["FEAT-001"], "reason": "Original required check"}
                         for value in criteria]}
        fixture.program = {"schema": "workflow/program-v2", "uat_criteria": [], "phases": phases,
            "slices": [{"id": "SLICE-001", "phase": "P1", "depends_on": [], "feature_ids": ["FEAT-001"],
                        "requirement_ids": ["REQ-001"], "criteria": ["AC-001"], "regression_criteria": [],
                        "change_kind": "non-runtime", "implementation_coverage": {"AC-001": ["core-check"]}}]}
        if completed_peer:
            fixture.program["slices"].append({**fixture.program["slices"][0], "id": "SLICE-002",
                "criteria": ["AC-002"], "implementation_coverage": {"AC-002": ["core-check"]}})
            fixture.objective["completion"] = {"boundary": "local-promoted", "live_operations": [],
                                               "allow_nonruntime_na": True}
        raw = json.dumps(self.manifest).encode()
        fixture.objective["inputs"] = {"manifest": "docs/contracts/manifest.json", "manifest_sha256": hashlib.sha256(raw).hexdigest(),
                                        "program_sha256": digest(fixture.program)}
        fixture.bundle_files = {"docs/contracts/manifest.json": raw, "docs/contracts/contract.json": contract}
        if completed_peer:
            import workflow_objectives as objectives
            accept = objectives.accept
            def select_outer(*args, **kwargs):
                result = accept(*args, **kwargs)
                fixture.project = Path(read(Path(result["run_dir"]) / "run.json")["project_root"])
                fixture.repo = Path(git(fixture.project, "rev-parse", "--show-toplevel"))
                return result
            with patch.object(objectives, "accept", side_effect=select_outer):
                fixture.publish_and_plan()
            self.assertTrue(read(fixture.run_dir / "run.json")["automatic_outer"])
        else:
            fixture.publish_and_plan()
        scope = fixture.project.relative_to(fixture.repo).as_posix()
        author_prefix = "tests/fixtures/material" if scope == "." else scope + "/tests/fixtures/material"
        self.run, self.f = fixture.run_dir, fixture
        state = read(self.run / "run.json")
        write(self.run / "current-state.json", {"state_version": 2, "run_id": self.run.name,
            "project_id": state["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
            "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        factory.activate(self.run, expected_policy=policy_digest(policy(self.run)), session=fixture.session)
        if completed_peer:
            from test_workflow_factory_program_revision import ProgramRevisionTests
            peer = ProgramRevisionTests()
            self.addCleanup(peer.doCleanups)
            peer.prepare_candidate(fixture, "SLICE-002")
            self.completed_peer = peer.deliver_candidate(fixture, "SLICE-002")
        text = fixture.plan.read_text().replace("# FEAT-001", "# SLICE-001").replace(
            "## Task Graph", f"- Initial TDD write claims: prefix: {author_prefix}\n\n## Task Graph").replace(
            "- Requirements: REQ-001", "- Requirements: REQ-001\n- Features: FEAT-001")
        fixture.plan.write_text(text)
        from workflow_task_acceptance import policy_path, SCHEMA
        check = {"kind": "command", "definition": {"id": "pair-check", "argv": ["{python}", "-I", "-c", "assert True"],
                 "execution_policy": {"observation_interval_seconds": 30, "deadline": None}, "environment_keys": []}}
        write(policy_path(fixture.plan), {"schema": SCHEMA, "tasks": {"TASK-001": {"requires": [], "criteria": [{
            "id": "core-check", "purpose": "implementation", "disposition": "check", "reason": "Observe original fixture check",
            "prerequisite": None, "resolution_stage": None, "check": check}]}}})
        from workflow_validation import plan_path
        final_check = {**check["definition"], "id": "core-check"}
        write(plan_path(fixture.plan), {"schema": "workflow/validation-plan-v3",
            "wave_checks": [final_check], "final_checks": [final_check], "task_checks": {"TASK-001": [final_check]}})
        coordinator = prepare_execution(self.run, fixture.project, "SLICE-001", fixture.plan, None, session=fixture.session)
        self.checkout = Path(coordinator["integration_worktree"])
        phase_checkpoint(self.run, {"current_phase": "sdlc-tdd", "status": "running"}, execution_id="SLICE-001", session=fixture.session)
        (self.run / "phase/SLICE-001/STEERING.md").chmod(0o600)
        paths = [f"{author_prefix}/case_{index:02d}.py" for index in range(59)]
        for index, name in enumerate(paths):
            destination = self.checkout / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(f"VALUE = {index}\n".encode())
            destination.chmod(0o600)
        batch = {"schema": "workflow/initial-tdd-author-batch-v1", "action": "capture", "nonce": "c" * 32,
                 "paths": paths, "changes": {}}
        batch_path = self.run / "context/capture.json"
        write(batch_path, batch)
        from test_workflow_author_operations import invocation
        with invocation(self.run, "SLICE-001", batch_path, digest(batch)):
            with author.begin(self.run, "SLICE-001", batch_path, digest(batch), session=fixture.session) as operation:
                result = author.apply_batch(operation)
        self.native = patch("workflow_author_native.verify_exec_terminal", return_value={
            "schema": "fixture/native-terminal", "exit_code": 0, "result_sha256": digest(result),
            "invocation_sha256": digest(operation.intent["invocation"])})
        self.native.start()
        self.addCleanup(self.native.stop)
        author.close(self.run, operation.identity, {"fixture": "typed-terminal-reader-seam"}, session=fixture.session)
        self.author_id = operation.identity
        self.files = read(author._root(self.run) / operation.identity / "body.json")["candidate"]["files"]
        self.proposal = self.proposal_artifact()

    def historical_review(self):
        from test_workflow_author_native import SESSION, ARCHIVE, call, output, chunk
        code = "synthetic reviewed literal file batch\n"
        rows = [{"type": "session_meta", "payload": {"id": SESSION}},
                call("call_fixture_original", code), output("call_fixture_original", chunk("fixture data complete", exit_code=0))]
        archive = self.f.home / "sessions" / ARCHIVE
        archive.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        raw = b"".join(json.dumps(row).encode() + b"\n" for row in rows)
        archive.write_bytes(raw)
        archive.chmod(0o600)
        records = [{"line": number, "sha256": hashlib.sha256(line).hexdigest(),
                    "type": rows[number - 1]["payload"]["type"],
                    "call_id": rows[number - 1]["payload"]["call_id"]}
                   for number, line in enumerate(raw.splitlines(keepends=True), 1) if number > 1]
        files = {name: {key: row[key] for key in ("sha256", "mode", "bytes")} for name, row in self.files.items()}
        chain = [{"call": 2, "output": 3, "input_sha256": hashlib.sha256(code.encode()).hexdigest(),
                  "output_index": 1, "chunk_id": "fixture", "poll_session_id": None}]
        value = {"schema": "workflow/material-prior-writer-review-v1", "run_id": self.run.name, "execution_id": "SLICE-001",
            "native_session": SESSION, "archive": ARCHIVE, "records": records,
            "batches": [{"shape": "data-only", "script": self.artifact("original-script.py", code.encode()),
                         "manifest": self.artifact("original-manifest.json", files), "files": files,
                         "chain": chain, "scope_observer": None}], "successors": [], "scope_observers": [],
            "runtime_cleanup": [], "current_files_sha256": digest(files)}
        return self.artifact("historical-review.json", self.reviewed(value))

    def proposal_artifact(self):
        import workflow_factory as factory
        from workflow_impact import _basis_path, CLAIM_SCHEMA
        from workflow_objectives import normalize
        from project_specs_lib.impact import statement_inventory
        old = read(self.run / "objective.json")
        next_objective = normalize(copy.deepcopy(self.f.objective))
        manifest = copy.deepcopy(self.manifest)
        report = b'{"context":"reviewed additional material context"}\n'
        manifest["sources"].append({"path": "docs/contracts/report.json", "sha256": hashlib.sha256(report).hexdigest(),
            "authority": "informative", "role": "context", "ids": [], "references": [], "id_field": None})
        manifest_raw = json.dumps(manifest).encode()
        next_objective["inputs"]["manifest"] = "docs/contracts/manifest.v2.json"
        next_objective["inputs"]["manifest_sha256"] = hashlib.sha256(manifest_raw).hexdigest()
        next_objective["scope"].append("Reviewed material context supplements the canonical contract")
        extracted = {key: [next_objective[key]] if key == "outcome" else next_objective[key]
                     for key in ("outcome", "scope", "constraints", "acceptance_criteria", "clarifications")}
        claim = {"schema": CLAIM_SCHEMA, "objective_id": old["objective_id"],
            "revision": f"r{len(old['revisions']) + 1:04d}",
            "intent_sha256": digest({key: value for key, value in next_objective.items() if key != "provenance"}),
            "declared_effects": ["design", "requirements"], "declared_plan_action": "replan_required",
            "dispositions": [{"statement": item["key"], "disposition": "changed_contract", "requirements": ["REQ-001"],
                              "design": ["FEAT-001"], "effects": ["design", "requirements"], "reason": None}
                             for item in statement_inventory(extracted)]}
        requirements = (self.f.project / "docs/requirements.md").read_bytes()
        design = (self.f.project / "docs/design.md").read_bytes().replace(
            b"#### Design Details\n", b"#### Design Details\n\nReviewed material context supplements this contract.\n")
        value = {"schema": "workflow/material-adoption-proposal-v1", "run_id": self.run.name, "execution_id": "SLICE-001",
            "expected_epoch": digest(factory.epoch(self.run)), "expected_objective": old["revisions"][-1]["sha256"],
            "expected_basis": read(_basis_path(self.run, "SLICE-001"))["sha256"], "author_operation": self.author_id,
            "prior_writers": self.historical_review(), "files": {
                "docs/requirements.md": self.artifact("requirements.md", requirements),
                "docs/design.md": self.artifact("design.md", design),
                "docs/contracts/report.json": self.artifact("report.json", report),
                "docs/contracts/manifest.v2.json": self.artifact("manifest.json", manifest_raw)},
            "objective": self.artifact("objective.json", next_objective), "program": self.artifact("program.json", self.f.program),
            "impact_claim": self.artifact("impact.json", claim), "publication_operation": "material-fixture",
            "commit_message": "docs: adopt reviewed material fixture"}
        return self.artifact("proposal.json", self.reviewed(value))

    def test_real_initial_author_capture_and_material_admission(self):
        self.fixture()
        before = {name: (self.checkout / name).read_bytes() for name in self.files}
        with custody.open_adoption(self.run, "SLICE-001", self.proposal, session=self.f.session) as operation:
            identity = operation.identity
        self.assertEqual(custody.selection(self.run)[1]["stage"], "admitted")
        self.assertEqual(before, {name: (self.checkout / name).read_bytes() for name in self.files})
        self.assertEqual(custody.selection(self.run)[0]["author"]["operation_id"], self.author_id)
        self.assertTrue((custody._root(self.run) / identity / "intent.json").is_file())

    def publish_planning(self, identity):
        """Synthetic reviewed phase decisions, published by the real fixed owners."""
        import workflow_material_adoption_integration as integration
        from workflow_phase import current
        from workflow_readiness import inputs
        plan = "plans/SLICE-001.plan.v2.md"
        machine = "phase/SLICE-001/steering/auto-steering.json"
        ledger = "phase/SLICE-001/STEERING.md"
        objective = read(self.run / "objective.json")["revisions"][-1]
        steering = read(self.run / machine)
        steering["entries"].append({"status": "resolved", "disposition": "resolved",
                                    "objective_sha256": objective["sha256"],
                                    "objective_revision": objective["revision"]})
        bodies = {plan: self.f.plan.read_bytes().replace(b"Plan v1", b"Plan v2"),
                  plan + ".lock": b"locked\n",
                  plan + ".validation.json": Path(str(self.f.plan) + ".validation.json").read_bytes(),
                  plan + ".acceptance.json": Path(str(self.f.plan) + ".acceptance.json").read_bytes(),
                  machine: (json.dumps(steering) + "\n").encode(),
                  ledger: b"# Synthetic fixture steering\n\nReviewed new material objective.\n"}
        files = {}
        for index, (name, raw) in enumerate(bodies.items()):
            path = self.run / name
            before = None if not path.exists() else {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "bytes": path.stat().st_size, "mode": path.stat().st_mode & 0o777}
            files[name] = {"before": before, "after": self.artifact(f"planning-{index}.bin", raw)}
        value = {"schema": "workflow/material-planning-artifacts-v1", "intent_sha256": identity,
                 "plan": plan, "files": files}
        integration.planning(self.run, "SLICE-001", self.proposal, session=self.f.session,
            substep="artifacts", reference=self.artifact("planning-artifacts.json", value))
        old = current(self.run, "SLICE-001")
        state = {**old, "checkpoint_id": f"checkpoint-{int(old['checkpoint_id'].split('-')[1]) + 1:04}",
                 "iteration": old["iteration"] + 1, "current_phase": "sdlc-create-plan", "status": "running"}
        value = {"schema": "workflow/material-planning-phase-v1", "intent_sha256": identity,
                 "before": digest(old), "state": state,
                 "fingerprints": dict(item.split(":", 1) for item in state.get("fingerprint_ids", []))}
        phase_reference = self.artifact("planning-phase.json", value)
        original_immutable = custody._immutable
        def before_phase_receipt(path, record):
            if path.name == "planning-phase.json":
                raise RuntimeError("fixture cut after canonical phase publication")
            return original_immutable(path, record)
        with patch.object(custody, "_immutable", side_effect=before_phase_receipt):
            with self.assertRaisesRegex(RuntimeError, "canonical phase"):
                integration.planning(self.run, "SLICE-001", self.proposal, session=self.f.session,
                    substep="phase", reference=phase_reference)
        self.assertEqual(custody.selection(self.run)[1]["status"], "interrupted")
        self.assertEqual(current(self.run, "SLICE-001"), state)
        with patch.object(integration, "_execute_planning", side_effect=AssertionError("effect replayed")):
            self.assertEqual(integration.reconcile(self.run, "SLICE-001", self.proposal,
                session=self.f.session)["substep"], "phase")
        projection = inputs(self.run, "SLICE-001", self.run / plan)
        value = {"schema": "workflow/material-planning-readiness-v1", "intent_sha256": identity,
                 "reviewed_inputs": projection["inputs_sha256"]}
        integration.planning(self.run, "SLICE-001", self.proposal, session=self.f.session,
            substep="readiness", reference=self.artifact("planning-readiness.json", value))
        from workflow_capacity import policy
        return {"plan": plan, "plan_sha256": hashlib.sha256(bodies[plan]).hexdigest(),
                "capacity": policy(self.run, execution_id="SLICE-001")["worker_limit"]}

    def test_complete_fixed_material_route_preserves_authoring(self):
        self.complete_route()

    def test_completed_delivery_survives_full_material_route(self):
        self.complete_route(completed_peer=True)

    def complete_route(self, *, completed_peer=False):
        import workflow_material_adoption_integration as integration
        import workflow_execution as engine
        from workflow_impact import _basis_path
        self.fixture(managed=True, completed_peer=completed_peer)
        peer_records = {name: integration._records(self.run / name) for name in (
            "execution/SLICE-002", "delivery/SLICE-002", "bases/SLICE-002", "repairs/SLICE-002")} if completed_peer else {}
        original = {name: ((self.checkout / name).read_bytes(), (self.checkout / name).stat().st_mode & 0o777)
                    for name in self.files}
        old_basis = read(_basis_path(self.run, "SLICE-001"))
        old_plan = self.f.plan.read_bytes()
        with custody.open_adoption(self.run, "SLICE-001", self.proposal, session=self.f.session) as operation:
            identity = operation.identity
        selected = custody.selection(self.run)
        from workflow_state import WorkflowError
        if completed_peer:
            self.assertEqual(set(selected[0]["inventory"]["completed"]), {"SLICE-002"})
            proof = self.run / "execution/SLICE-002/terminations/TASK-001.json"
            raw_proof = proof.read_bytes()
            proof.write_bytes(raw_proof + b"\n")
            try:
                with self.assertRaisesRegex(WorkflowError, "completed cohort"):
                    with custody.open_adoption(self.run, "SLICE-001", self.proposal, session=self.f.session):
                        self.fail("completed peer evidence drift admitted")
            finally:
                proof.write_bytes(raw_proof)
        from workflow_factory import queue_change
        with self.assertRaises(WorkflowError):
            queue_change(self.run, {"reference": self.proposal["reference"], "sha256": self.proposal["sha256"],
                         "reason": "Outside the admitted fixed stage"},
                         expected_epoch=read(self.run / self.proposal["reference"])["expected_epoch"], session=self.f.session)
        self.assertEqual(custody.selection(self.run), selected)
        with self.assertRaises(WorkflowError):
            with custody.open_adoption(self.run, "SLICE-001", self.proposal, session="foreign-native-coordinator"):
                self.fail("foreign coordinator admitted")
        path = self.checkout / next(iter(original))
        raw = path.read_bytes()
        path.write_bytes(raw + b"# foreign drift\n")
        try:
            with self.assertRaises(WorkflowError):
                with custody.open_adoption(self.run, "SLICE-001", self.proposal, session=self.f.session):
                    self.fail("changed captured bytes admitted")
        finally:
            path.write_bytes(raw)
        self.assertEqual(custody.selection(self.run), selected)
        recorded_commands = {}
        original_command = custody._ChildRecorder.command
        def observe_command(recorder, identity, argv, cwd):
            recorded_commands[digest(argv)] = argv
            return original_command(recorder, identity, argv, cwd)
        command_observer = patch.object(custody._ChildRecorder, "command", observe_command)
        command_observer.start()
        self.addCleanup(command_observer.stop)
        for stage, _ in custody.STAGES[:6]:
            with self.subTest(stage=stage):
                print(f"MATERIAL_STAGE_BEGIN {stage}", flush=True)
                if stage == "admitted":
                    original_immutable = custody._immutable
                    def after_receipt(path, record):
                        result = original_immutable(path, record)
                        if path.name == "stage-0000.json":
                            raise RuntimeError("fixture cut after immutable stage receipt")
                        return result
                    with patch.object(custody, "_immutable", side_effect=after_receipt):
                        with self.assertRaisesRegex(RuntimeError, "immutable stage"):
                            integration.advance(self.run, "SLICE-001", self.proposal, session=self.f.session, stage=stage)
                    self.assertEqual(custody.selection(self.run)[1]["status"], "interrupted")
                    # Reconciliation authenticates effects; it may never invoke
                    # the source publication body again, even after a cut.
                    with patch.object(integration, "_execute_stage", side_effect=AssertionError("effect replayed")):
                        integration.reconcile(self.run, "SLICE-001", self.proposal, session=self.f.session)
                else:
                    try:
                        integration.advance(self.run, "SLICE-001", self.proposal, session=self.f.session, stage=stage)
                    except BaseException:
                        for row in operation.children():
                            for command in row["commands"]:
                                result = command["result"]
                                if result and (result["exit_code"] not in command["accepted_exits"]
                                               or result["stop_reason"] != "exited"
                                               or not result["local_group_quiescent"]
                                               or not all(stream["complete"] for stream in result["streams"].values())):
                                    # Synthetic fixture argv only; no real RUN, keys or config values.
                                    print("FIXTURE_CHILD_DENIAL", recorded_commands.get(command["argv_sha256"]),
                                          result, flush=True)
                        raise
                print(f"MATERIAL_STAGE_END {stage}", flush=True)
                self.assertEqual(original, {name: ((self.checkout / name).read_bytes(),
                    (self.checkout / name).stat().st_mode & 0o777) for name in self.files})
        arguments = self.publish_planning(identity)
        integration.advance(self.run, "SLICE-001", self.proposal, session=self.f.session,
                            stage="adopted_awaiting_replan", arguments=arguments)
        integration.advance(self.run, "SLICE-001", self.proposal, session=self.f.session, stage="replanned")
        self.assertEqual(custody.selection(self.run)[1]["status"], "complete")
        self.assertIsNone(read(self.run / "run.json")["fence"])
        self.assertNotEqual(read(_basis_path(self.run, "SLICE-001")), old_basis)
        self.assertEqual(self.f.plan.read_bytes(), old_plan)
        coordinator = engine._load_coordinator(self.run, "SLICE-001")
        self.assertEqual(coordinator["plan_digest"], arguments["plan_sha256"])
        self.assertEqual(coordinator["status"], "prepared")
        self.assertEqual(original, {name: ((self.checkout / name).read_bytes(),
            (self.checkout / name).stat().st_mode & 0o777) for name in self.files})
        self.assertTrue(all(row["status"] == "quiescent" for row in operation.children()))
        if completed_peer:
            from workflow_delivery import verify_completion_with_admission
            completion, _ = verify_completion_with_admission(self.run, self.completed_peer)
            self.assertEqual(completion, self.completed_peer)
            self.assertEqual({name: integration._records(self.run / name) for name in peer_records}, peer_records)


class HistoricalReviewTests(unittest.TestCase):
    artifact = MaterialIntegrationTests.artifact
    reviewed = MaterialIntegrationTests.reviewed
    historical_review = MaterialIntegrationTests.historical_review

    def test_exact_read_command_and_inventory_bounds(self):
        import workflow_material_adoption_integration as integration
        from workflow_state import WorkflowError
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            adapter = integration._Adapter(root, "SLICE-001", {}, "fixture", {"commit_message": "fixture"})
            intent = {"aggregate": str(root), "project": str(root), "execution_id": "SLICE-001",
                      "coordinator": {"integration_worktree": str(root), "git_common_dir": str(root / ".git"),
                                      "project_root": str(root), "base_branch": "codex/fixture/topic",
                                      "owner": "agentic-sdlc"},
                      "inventory": {"completed": {}}}
            with patch.object(integration._Adapter, "custody_check"):
                self.assertEqual(adapter.command_allowed(root, intent, {"stage": "aggregate_committed"},
                    ["git", "-C", str(root), "symbolic-ref", "--short", "HEAD"], root), [0])
                for arguments in (["HEAD", "refs/heads/other"], ["--delete", "HEAD"], ["--short", "refs/heads/other"]):
                    with self.subTest(arguments=arguments), self.assertRaises(WorkflowError):
                        adapter.command_allowed(root, intent, {"stage": "aggregate_committed"},
                            ["git", "-C", str(root), "symbolic-ref", *arguments], root)
                import workflow_execution as engine
                branch = f"refs/heads/codex/agentic-sdlc/{engine._safe_id(root.name)}/slice-001/wave-001/task-001"
                command = ["git", "show-ref", "--verify", "--quiet", branch]
                self.assertEqual(adapter.command_allowed(root, intent, {"stage": "adopted_awaiting_replan"}, command, root), [0, 1])
                for bad, stage in ((command, "admitted"), ([*command[:-1], branch.replace("slice-001", "slice-002")], "adopted_awaiting_replan")):
                    with self.subTest(command=bad, stage=stage), self.assertRaises(WorkflowError):
                        adapter.command_allowed(root, intent, {"stage": stage}, bad, root)
                from worktree_manager import CONFIG_FIELDS
                import re
                base = intent["coordinator"]["base_branch"]
                pattern = "^branch\\." + re.escape(base) + "\\.(" + "|".join(
                    re.escape(value.lower()) for value in CONFIG_FIELDS.values()) + ")$"
                config_reads = [["--local", "--get", f"branch.{base}.worktreeSkillTaskLaneId"],
                                ["get", "--local", "--all", "--show-names", "--regexp", "--null", pattern]]
                for options in config_reads:
                    self.assertEqual(adapter.command_allowed(root, intent, {"stage": "canonical_published"},
                        ["git", "config", *options], root), [0, 1])
                for options in (["--local", "--get", "credential.helper"],
                                ["--local", "--get", "branch.foreign.worktreeSkillTaskLaneId"],
                                ["--local", f"branch.{base}.worktreeSkillTaskLaneId", "new"],
                                ["get", "--local", "--all", "--regexp", "branch.*"]):
                    with self.subTest(options=options), self.assertRaises(WorkflowError):
                        adapter.command_allowed(root, intent, {"stage": "canonical_published"},
                            ["git", "config", *options], root)
                self.assertEqual(adapter.command_allowed(root, intent, {"stage": "canonical_published"},
                    ["git", "merge-base", "--is-ancestor", "a" * 40, "b" * 40], root), [0])
                with self.assertRaises(WorkflowError):
                    adapter.command_allowed(root, intent, {"stage": "canonical_published"},
                        ["git", "merge-base", "--is-ancestor", "HEAD", "foreign"], root)
            (root / "a").mkdir()
            (root / "a/b").mkdir()
            (root / "a/b/proof").write_bytes(b"original")
            before = integration._records(root)
            self.assertEqual(set(before), {"a/b/proof"})
            with patch.object(integration, "MAX_INVENTORY_ENTRIES", 2), self.assertRaisesRegex(WorkflowError, "entry bound"):
                integration._records(root)
            (root / "a/b/proof").write_bytes(b"changed")
            self.assertNotEqual(integration._records(root), before)
            (root / "linked").symlink_to(root / "a")
            with self.assertRaisesRegex(WorkflowError, "linked"):
                integration._records(root)

    def test_exact_original_archive_partition_and_tamper_denials(self):
        import workflow_material_adoption_integration as integration
        from workflow_state import WorkflowError
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            self.run = root / "run-fixture"
            self.f = SimpleNamespace(home=root / "home")
            self.files = {"tests/fixture.py": {"sha256": "a" * 64, "mode": 0o600, "bytes": 17}}
            with patch.dict(os.environ, {"CODEX_HOME": str(self.f.home), "CLAUDE_CONFIG_DIR": str(self.f.home)}):
                reference = self.historical_review()
                original = integration._json_file(self.run, reference)
                result = integration.verify_prior_writers(self.run, "SLICE-001", reference, self.files)
                self.assertEqual(result["files_sha256"], digest(self.files))
                cases = []
                changed = copy.deepcopy(original)
                changed["batches"][0]["chain"][0]["output_index"] = 2
                cases.append(changed)
                changed = copy.deepcopy(original)
                changed["batches"][0]["files"]["tests/fixture.py"]["sha256"] = "b" * 64
                cases.append(changed)
                changed = copy.deepcopy(original)
                changed["records"][0]["sha256"] = "b" * 64
                cases.append(changed)
                changed = copy.deepcopy(original)
                changed["batches"].append(copy.deepcopy(changed["batches"][0]))
                cases.append(changed)
                changed = copy.deepcopy(original)
                changed["batches"][0]["shape"] = "data-and-synchronous-observer"
                cases.append(changed)
                for index, changed in enumerate(cases):
                    changed.pop("review")
                    candidate = self.artifact(f"negative-{index}.json", self.reviewed(changed))
                    with self.subTest(index=index), self.assertRaises(WorkflowError):
                        integration.verify_prior_writers(self.run, "SLICE-001", candidate, self.files)


if __name__ == "__main__":
    unittest.main()
