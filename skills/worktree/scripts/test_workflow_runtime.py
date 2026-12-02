"""Runtime transition boundaries with disposable runs; no native activation claim."""
import json
import os
from pathlib import Path
import shutil
import sys
import subprocess
import unittest
from unittest import mock

import test_workflow_automatic as fixtures
from workflow_state import WorkflowError, digest, read, write
import workflow_runtime as runtime


class RuntimeTests(unittest.TestCase):
    setUp = fixtures.AutomaticTests.setUp
    git = staticmethod(fixtures.AutomaticTests.git)

    def continue_unbound(self, session="successor", **kwargs):
        import workflow_objectives as objectives
        return objectives.continue_run(self.repo, self.home,
                                       getattr(self, "workflow_owner", "implement"), session, **kwargs)

    def test_source_provenance_ignores_product_git_overrides_without_relaxing_product_scope(self):
        import workflow_objectives as objectives
        catalog = Path(runtime.__file__).resolve().parents[2]
        original = runtime.source_provenance(catalog)
        overlay = {"SKILLS_GIT_PROFILE": str(self.home / "missing-product-profile.json"),
                   "GIT_DIR": str(self.repo / ".git"), "GIT_WORK_TREE": str(self.repo),
                   "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "alias.unused",
                   "GIT_CONFIG_VALUE_0": "!exit 77"}
        with mock.patch.dict(os.environ, overlay):
            self.assertEqual(runtime.source_provenance(catalog), original)
            self.assertEqual({key: os.environ[key] for key in overlay}, overlay)
            with self.assertRaises(WorkflowError):
                objectives._git(catalog, "rev-parse", "HEAD")

    def test_missing_binding_cli_transfers_only_metadata_before_explicit_adoption(self):
        current = runtime.binding(self.run)
        (self.run / "runtime/current.json").unlink()
        for relative in ("current-state.json", "repairs/FEAT-001/repair-control.json",
                         "plans/FEAT-001.plan.v1.md.lock"):
            write(self.run / relative, {"paused": True, "attempts": 2, "iteration_count": 200})
        retained = {p: p.read_bytes() for p in self.run.rglob("*") if p.is_file() and p.name != "run.json"}
        before = read(self.run / "run.json")
        entry = Path(runtime.__file__).with_name("workflow_intake.py")
        args = [sys.executable, "-B", str(entry), "--owner", getattr(self, "workflow_owner", "implement"),
                "continue", "--project-root", str(self.repo)]
        result = subprocess.run(args, env={**os.environ, "CODEX_THREAD_ID": "successor"},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        sdlc = getattr(self, "workflow_owner", "implement") == "agentic-sdlc"
        self.assertEqual(json.loads(result.stdout)["status"], "HQ_BOUND" if sdlc else "RUNTIME_ADOPTION_REQUIRED")
        self.assertFalse(json.loads(result.stdout)["execution_resumed"])
        import workflow_objectives as objectives
        self.assertEqual(read(self.run / "run.json"), before if sdlc else
                         {**before, "coordinator_session_sha256": objectives.session_hash("successor")})
        for path, value in retained.items():
            self.assertEqual(path.read_bytes(), value)
        if sdlc:
            # Public SDLC is HQ-only; recovery/adoption is covered by HQ tests.
            self.assertFalse((self.run / "runtime/current.json").exists())
            return
        with mock.patch("workflow_automatic.ensure", side_effect=AssertionError("allocation")), \
                mock.patch.object(objectives, "_acquire_intake_lease", side_effect=AssertionError("lease")), \
                mock.patch("workflow_corrections.pause", side_effect=AssertionError("resume")):
            self.assertEqual(self.continue_unbound()["status"], "RUNTIME_ADOPTION_REQUIRED")
        self.assertFalse((self.run / "runtime/current.json").exists())
        review = "context/initial-runtime-review.json"
        candidate = {"version": current["version"], "previous": None, "review": review}
        write(self.run / review, {"schema": "workflow/runtime-review-v1", **candidate,
                                 "tests": "passed", "compatibility": "passed", "outcome": "passed"})
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "successor"}):
            candidate_path = self.run / "context/runtime-adoption-candidate.json"
            write(candidate_path, candidate)
            # Exercise the immutable packaged entrypoint itself. Its source
            # identity must resolve through the manifest, not its non-Git path.
            adopted = subprocess.run([sys.executable, "-B", str(Path(current["catalog"]) / "worktree/scripts/workflow_intake.py"),
                                      "--owner", "implement", "adopt-runtime", "--run-dir", str(self.run),
                                      "--candidate", str(candidate_path)], capture_output=True, text=True)
            self.assertEqual(adopted.returncode, 0, adopted.stdout + adopted.stderr)
            self.assertEqual(json.loads(adopted.stdout)["status"], "ADOPTED")
            self.assertEqual(self.continue_unbound()["status"], "CONTINUE")
        self.assertTrue(read(self.run / "current-state.json")["paused"])
        self.assertEqual(read(self.run / "repairs/FEAT-001/repair-control.json")["attempts"], 2)

    def test_unbound_continue_preserves_quiescence_and_custody_denials(self):
        (self.run / "runtime/current.json").unlink()
        before = (self.run / "run.json").read_bytes()
        for target in ("workflow_objectives._writers_quiescent", "workflow_resources.require_released",
                       "workflow_author_operations.guard_mutation"):
            with self.subTest(target=target), mock.patch(target, side_effect=WorkflowError("BUSY", "retained owner")):
                with self.assertRaisesRegex(WorkflowError, "retained owner"):
                    self.continue_unbound()
            self.assertEqual((self.run / "run.json").read_bytes(), before)

    def test_unbound_continue_rejects_policy_or_input_changes(self):
        (self.run / "runtime/current.json").unlink()
        before = (self.run / "run.json").read_bytes()
        for changes in ({"input_dependencies": {}}, {"max_parallel_workers": 4},
                        {"min_available_memory_gib": 4}):
            with self.subTest(changes=changes), self.assertRaisesRegex(WorkflowError, "before revising"):
                self.continue_unbound(**changes)
            self.assertEqual((self.run / "run.json").read_bytes(), before)

    def test_unbound_continue_requires_registered_home_and_outer(self):
        import workflow_projects as projects
        (self.run / "runtime/current.json").unlink()
        before = (self.run / "run.json").read_bytes()
        row = projects.get(self.run)
        for changed in (None, {**row, "home": str(self.home / "foreign")}, {**row, "outer": None}):
            with self.subTest(row=changed), mock.patch.object(projects, "get", return_value=changed):
                with self.assertRaisesRegex(WorkflowError, "registered owned execution"):
                    self.continue_unbound()
            self.assertEqual((self.run / "run.json").read_bytes(), before)

    def test_unbound_continue_preserves_handoff_owner_exclusions(self):
        import workflow_objectives as objectives
        (self.run / "runtime/current.json").unlink()
        before = read(self.run / "run.json")
        for changes in ({"fence": "session-handoff"}, {"session_handoff": "retained"},
                        {"coordinator_history": [{"session_sha256": objectives.session_hash("successor"),
                                                  "handoff_sha256": "a" * 64}]}):
            write(self.run / "run.json", {**before, **changes})
            frozen = (self.run / "run.json").read_bytes()
            with self.subTest(changes=changes), self.assertRaises(WorkflowError):
                self.continue_unbound()
            self.assertEqual((self.run / "run.json").read_bytes(), frozen)

    def test_invalid_existing_binding_cannot_enter_metadata_continuation(self):
        pointer = self.run / "runtime/current.json"
        before = (self.run / "run.json").read_bytes()
        write(pointer, {"schema": "invalid"})
        with self.assertRaises(WorkflowError):
            self.continue_unbound()
        self.assertEqual((self.run / "run.json").read_bytes(), before)
        pointer.unlink()
        pointer.symlink_to(self.root / "absent")
        with self.assertRaises(WorkflowError):
            self.continue_unbound()
        self.assertEqual((self.run / "run.json").read_bytes(), before)
        directory = self.run / "runtime"
        moved = self.root / "moved-runtime"
        directory.rename(moved)
        directory.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(WorkflowError):
            self.continue_unbound()
        self.assertEqual((self.run / "run.json").read_bytes(), before)

    def test_unbound_continue_authenticates_explicit_takeover(self):
        import workflow_objectives as objectives
        (self.run / "runtime/current.json").unlink()
        run = read(self.run / "run.json")
        run["session_handoff"] = "retained-successor-binding"
        write(self.run / "run.json", run)
        before = (self.run / "run.json").read_bytes()
        path = self.run / "takeovers/observed.json"
        evidence = {"schema": "workflow/coordinator-takeover-v1",
                    "prior_coordinator_session_sha256": "f" * 64,
                    "observer_session_sha256": objectives.session_hash("successor"),
                    "coordinator_status": "terminated", "coordinator_native_handle": "fixture-former",
                    "observation": "Synthetic test observation, not native proof", "workers": []}
        write(path, evidence)
        with self.assertRaisesRegex(WorkflowError, "exact native coordinator"):
            self.continue_unbound(takeover=path)
        self.assertEqual((self.run / "run.json").read_bytes(), before)
        evidence["prior_coordinator_session_sha256"] = run["coordinator_session_sha256"]
        write(path, evidence)
        self.assertEqual(self.continue_unbound(takeover=path)["status"], "RUNTIME_ADOPTION_REQUIRED")
        self.assertEqual(read(self.run / "run.json")["coordinator_history"][-1]["takeover_sha256"], digest(evidence))

    def test_unbound_dispatch_requires_exact_continue_action(self):
        (self.run / "runtime/current.json").unlink()
        owner = getattr(self, "workflow_owner", "implement")
        args = ["--owner", owner, "settle-objective", "--run-dir", str(self.run), "--claim", "continue"]
        with mock.patch.object(runtime.os, "execv") as execute, self.assertRaises(WorkflowError):
            runtime.dispatch(Path(runtime.__file__).with_name("workflow_intake.py"), args)
        execute.assert_not_called()

    def candidate(self, number):
        current = runtime.binding(self.run)
        source = self.root / ("runtime-source-" + str(number))
        shutil.copytree(current["catalog"], source)
        instruction = source / "implement/SKILL.md"
        instruction.chmod(0o600)
        instruction.write_text(instruction.read_text() + "\nQualified fixture revision " + str(number) + "\n")
        bundle = runtime.build(source, self.home, identity_catalog=runtime.identity_catalog(Path(current["catalog"])))
        previous = digest(read(self.run / "runtime/current.json"))
        review = "context/runtime-review-" + str(number) + ".json"
        write(self.run / review, {"schema": "workflow/runtime-review-v1", "version": bundle["sha256"],
                               "previous": previous, "tests": "passed", "compatibility": "passed", "outcome": "passed"})
        return {"version": bundle["sha256"], "previous": previous, "review": review}

    def test_repeated_adoption_preserves_assignment_pause_and_budget_bytes(self):
        first = runtime.binding(self.run)
        assignment = {"run_dir": str(self.run), "execution_helper": first["catalog"] + "/worktree/scripts/workflow_transition.py"}
        from workflow_worker_contract import stable_digest
        assignment["assignment_digest"] = stable_digest(assignment)
        write(self.run / "execution/fixture/assignment.json", assignment)
        write(self.run / "execution/FEAT-001/assignments/WAVE-001/TASK-001.json", assignment)
        retained = {}
        for relative in ("current-state.json", "repairs/FEAT-001/control.json", "plans/FEAT-001.plan.v1.md.lock"):
            path = self.run / relative
            write(path, {"fixture": relative, "paused": True, "attempts": 2})
            retained[path] = path.read_bytes()
        retained[self.run / "run.json"] = (self.run / "run.json").read_bytes()
        for number in (1, 2):
            candidate = self.candidate(number)
            runtime.adopt(self.run, "automatic-test", candidate)
            self.assertEqual(runtime.assignment_helper(assignment), Path(runtime.binding(self.run)["catalog"]) / "worktree/scripts/workflow_transition.py")
            self.assertEqual(runtime.adopt(self.run, "automatic-test", candidate)["version"], candidate["version"])
        for path, contents in retained.items():
            self.assertEqual(path.read_bytes(), contents)

    def test_active_author_custody_blocks_adoption(self):
        candidate = self.candidate(1)
        before = (self.run / "runtime/current.json").read_bytes()
        with mock.patch("workflow_author_operations.guard_mutation", side_effect=WorkflowError("AUTHOR_BUSY", "active author")) as guard:
            with self.assertRaisesRegex(WorkflowError, "active author"):
                runtime.adopt(self.run, "automatic-test", candidate)
        guard.assert_called_once_with(self.run, "helpers")
        self.assertEqual((self.run / "runtime/current.json").read_bytes(), before)

    def test_pin_replays_after_provenance_publication(self):
        pointer = self.run / "runtime/current.json"
        before = pointer.read_bytes()
        pointer.unlink()
        runtime.pin(self.run)
        self.assertEqual(pointer.read_bytes(), before)

    def test_bundle_keeps_required_test_verification_instructions(self):
        catalog = Path(runtime.binding(self.run)["catalog"])
        relative = "worktree/references/test-verification-continuation.md"
        self.assertEqual((catalog / relative).read_bytes(),
                         (Path(runtime.__file__).resolve().parents[2] / relative).read_bytes())

    def test_reviewed_bundle_replays_interruption_before_executable_mode(self):
        catalog = Path(runtime.binding(self.run)["catalog"])
        files = runtime.inventory(catalog)
        executable = "worktree/scripts/workflow_intake.py"
        modes = {name: "100755" if name == executable else "100644" for name in files}
        provenance = {"commit": "a" * 40, "result_sha256": "b" * 64,
                      "repository": str(self.repo / ".git"), "scope": "skills"}
        chmod = Path.chmod
        def interrupted(path, mode, **kwargs):
            if str(path).endswith("/catalog/" + executable):
                raise RuntimeError("interrupted before executable mode")
            return chmod(path, mode, **kwargs)
        with mock.patch.object(runtime, "reviewed_inventory", return_value=(files, modes)):
            with mock.patch.object(Path, "chmod", interrupted):
                with self.assertRaisesRegex(RuntimeError, "interrupted before executable mode"):
                    runtime.build(catalog, self.home, reviewed_source=provenance)
            bundle = runtime.build(catalog, self.home, reviewed_source=provenance)
        self.assertTrue((Path(bundle["catalog"]) / executable).stat().st_mode & 0o111)
        runtime.verify(Path(bundle["catalog"]).parent, bundle["sha256"])

    def test_initial_bundle_binds_source_modes_and_rejects_mode_tampering(self):
        catalog = self.home / "mode-source"
        shutil.copytree(runtime.binding(self.run)["catalog"], catalog)
        relative = "worktree/scripts/workflow_intake.py"
        source = catalog / relative
        source.chmod(0o400)
        first = runtime.build(catalog, self.home)
        source.chmod(0o500)
        second = runtime.build(catalog, self.home)
        self.assertNotEqual(first["sha256"], second["sha256"])
        target = Path(second["catalog"]) / relative
        target.chmod(0o400)
        with self.assertRaisesRegex(WorkflowError, "executable mode changed"):
            runtime.verify(target.parents[3], second["sha256"])

    def test_initial_bundle_replays_interruption_with_frozen_modes(self):
        catalog = Path(runtime.binding(self.run)["catalog"])
        relative = "worktree/scripts/workflow_intake.py"
        home = self.home / "copy-interruption"
        chmod = Path.chmod
        def interrupted(path, mode, **kwargs):
            if str(path).endswith("/catalog/" + relative):
                raise RuntimeError("interrupted before mode")
            return chmod(path, mode, **kwargs)
        with mock.patch.object(Path, "chmod", interrupted):
            with self.assertRaisesRegex(RuntimeError, "interrupted before mode"):
                runtime.build(catalog, home)
        bundle = runtime.build(catalog, home)
        manifest = read(Path(bundle["catalog"]).parent / "manifest.json")
        self.assertEqual(set(manifest["modes"]), set(manifest["files"]))
        self.assertEqual(bool((Path(bundle["catalog"]) / relative).stat().st_mode & 0o111),
                         manifest["modes"][relative] == "100755")
        runtime.verify(Path(bundle["catalog"]).parent, bundle["sha256"])

    def test_historical_byte_only_bundle_remains_bound_through_adoption(self):
        current = runtime.binding(self.run)
        original = Path(current["catalog"]).parent
        manifest = read(original / "manifest.json")
        manifest.pop("modes", None)
        historical_key = digest(manifest)
        historical = original.parent / historical_key
        if historical != original:
            shutil.copytree(original / "catalog", historical / "catalog")
            write(historical / "manifest.json", manifest)
        pointer = read(self.run / "runtime/current.json")
        pointer["version"] = historical_key
        write(self.run / "runtime/versions" / (digest(pointer) + ".json"), pointer)
        write(self.run / "runtime/current.json", pointer)
        before = (historical / "manifest.json").read_bytes()
        self.assertEqual(runtime.binding(self.run)["version"], historical_key)
        candidate = {"version": current["version"], "previous": digest(pointer),
                     "review": "context/historical-mode-adoption.json"}
        write(self.run / candidate["review"], {"schema": "workflow/runtime-review-v1", **candidate,
                                              "tests": "passed", "compatibility": "passed", "outcome": "passed"})
        self.assertEqual(runtime.adopt(self.run, "automatic-test", candidate)["status"], "ADOPTED")
        self.assertEqual((historical / "manifest.json").read_bytes(), before)
        self.assertEqual(runtime.binding(self.run)["version"], current["version"])

    def test_assignment_selector_dispatches_only_to_bound_runtime(self):
        current = runtime.binding(self.run)
        assignment = self.run / "execution/fixture/assignment.json"
        write(assignment, {"run_dir": str(self.run)})
        entry = Path(runtime.__file__).with_name("workflow_transition.py")
        with mock.patch.object(runtime.os, "execv") as execute:
            runtime.dispatch(entry, ["check-result", "--assignment=" + str(assignment), "--result", "fixture.json"])
        self.assertEqual(execute.call_args.args[1][2], current["catalog"] + "/worktree/scripts/workflow_transition.py")

    def test_option_values_cannot_bypass_or_change_dispatch(self):
        entry = Path(runtime.__file__).with_name("workflow_transition.py")
        for message in (["--message", "adopt-runtime"], ["--message=--help"]):
            args = ["seal-tdd-base", "--run-dir=" + str(self.run), "--execution", "FEAT-001", *message]
            with mock.patch.object(runtime.os, "execv") as execute:
                runtime.dispatch(entry, args)
            self.assertEqual(execute.call_args.args[1][3:], args)

    def test_unbound_assignment_requires_explicit_upgrade(self):
        (self.run / "runtime/current.json").unlink()
        with self.assertRaises(WorkflowError) as error:
            runtime.assignment_helper({"run_dir": str(self.run), "execution_helper": str(Path(runtime.__file__).with_name("workflow_transition.py"))})
        self.assertEqual(error.exception.code, "WORKFLOW_UPGRADE_REQUIRED")

    def test_assignment_batch_cannot_select_only_its_last_runtime(self):
        current = runtime.binding(self.run)
        paths = [self.run / "execution/fixture" / (name + ".json") for name in ("first", "second")]
        for path in paths:
            write(path, {"run_dir": str(self.run)})
        with mock.patch.object(runtime, "binding", side_effect=[current, {**current, "version": "f" * 64}, current]), \
                mock.patch.object(runtime.os, "execv") as execute:
            with self.assertRaisesRegex(WorkflowError, "crosses pinned runtime versions"):
                runtime.dispatch(Path(runtime.__file__).with_name("workflow_dispatch.py"),
                                 ["--assignment", str(paths[0]), "--assignment=" + str(paths[1])])
        execute.assert_not_called()

    def test_subparser_rejects_abbreviated_run_selector(self):
        import workflow_transition
        import contextlib
        import io
        args = ["seal-tdd", "--run-d", str(self.run), "--execution", "FEAT-001", "--message", "fixture"]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            workflow_transition.parser().parse_args(args)
        self.assertEqual(error.exception.code, 2)

    def test_clean_cli_bootstraps_and_uses_the_pinned_runtime(self):
        entry = Path(runtime.__file__).with_name("workflow_intake.py")
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        result = subprocess.run([sys.executable, "-B", str(entry), "--owner", getattr(self, "workflow_owner", "implement"),
                                 "observe", "--project-root", str(self.repo)], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(json.loads(result.stdout)["run_dir"], str(self.run))
        statistics = entry.with_name("workflow_statistics.py")
        result = subprocess.run([sys.executable, "-B", str(statistics), "checkpoint", "--run-dir", str(self.run)],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_another_bundle_does_not_change_existing_binding(self):
        before = (self.run / "runtime/current.json").read_bytes()
        candidate = self.candidate(1)
        self.assertNotEqual(candidate["version"], json.loads(before)["version"])
        self.assertEqual((self.run / "runtime/current.json").read_bytes(), before)
        runtime.binding(self.run)

    def test_unmanaged_retained_run_is_rejected_before_adoption_publication(self):
        candidate = self.candidate(1)
        import workflow_projects as projects
        row = projects.get(self.run)
        before = {str(p): p.read_bytes() for p in self.run.rglob("*.json")}
        with mock.patch.object(projects, "get", return_value={**row, "outer": None}):
            with self.assertRaisesRegex(WorkflowError, "no isolated checkout"):
                runtime.adopt(self.run, "automatic-test", candidate)
        self.assertEqual(before, {str(p): p.read_bytes() for p in self.run.rglob("*.json")})

    def test_runtime_adoption_reports_frozen_basis_requalification(self):
        fixtures.AutomaticTests.freeze_basis(self)
        basis = self.run / "objective-impact/execution/FEAT-001.json"
        before = basis.read_bytes()
        result = runtime.adopt(self.run, "automatic-test", self.candidate(1))
        self.assertEqual(result["status"], "ADOPTED_REQUALIFICATION_REQUIRED")
        self.assertEqual(result["qualification"]["FEAT-001"]["basis"], read(basis))
        self.assertEqual(basis.read_bytes(), before)

    def test_owned_process_keeps_cache_outputs_private_and_rejects_escape(self):
        from workflow_process import run_owned, Capture
        command = [sys.executable, "-B", "-c", "import json,os; print(json.dumps({key:os.environ[key] for key in ['TMPDIR','XDG_CACHE_HOME','UV_CACHE_DIR','PIP_CACHE_DIR','npm_config_cache','GRADLE_USER_HOME']}))"]
        result = run_owned(command, cwd=self.outer, workspace_run=self.run,
                           stdout_capture=Capture(8192))
        self.assertEqual(result["exit_code"], 0)
        private = self.run / "runtime/process-storage"
        for value in json.loads(result["stdout"]["data"]).values():
            self.assertTrue(Path(value).is_relative_to(private))
        link = self.outer / "human-link"
        link.symlink_to(self.repo, target_is_directory=True)
        for cwd, outputs in ((self.repo, ()), (self.outer, (self.repo / "output",)),
                             (link, ()), (self.outer, (link / "output",))):
            with self.subTest(cwd=cwd, outputs=outputs), self.assertRaises(WorkflowError):
                run_owned(command, cwd=cwd, workspace_run=self.run, output_paths=outputs)


class SdlcRuntimeTests(RuntimeTests):
    workflow_owner = "agentic-sdlc"


if __name__ == "__main__":
    unittest.main()
