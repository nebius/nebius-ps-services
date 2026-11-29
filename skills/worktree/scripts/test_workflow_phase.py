"""Independent phase state and crash replay, with synthetic coordinator identity."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import workflow_phase as phase
from workflow_state import WorkflowError, digest, read, write


class PhaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve() / "run-test"
        self.run_record = {"run_id": self.run.name, "project_id": "fixture", "owner": "agentic-sdlc", "project_root": str(self.run)}
        self.objective = {"revisions": [{"sha256": "a" * 64}]}
        write(self.run / "run.json", self.run_record)
        write(self.run / "current-state.json", {"current_execution": None, "current_phase": "sdlc-start"})
        patch = mock.patch("workflow_objectives.authorize_coordinator", return_value=(self.run_record, self.objective))
        patch.start()
        self.addCleanup(patch.stop)
        claim = mock.patch("workflow_program.claim_slice", return_value=None)
        claim.start()
        self.addCleanup(claim.stop)

    def register(self, execution="SLICE-001"):
        return phase.register(self.run, execution, objective_sha256="a" * 64, session="fixture")

    def change(self, execution, **changes):
        old = phase.current(self.run, execution)
        number = int(old["checkpoint_id"].split("-")[-1]) + 1
        value = {**old, "checkpoint_id": f"checkpoint-{number:04}", "iteration": old["iteration"] + 1, **changes}
        return old, value

    def test_skill_and_output_phase_tokens_publish_without_rewriting_history(self):
        self.register()
        sibling = self.register("SLICE-002")
        global_before = (self.run / "current-state.json").read_bytes()
        for token in (
            "align", "troubleshoot", "create-pr", "review-pr", "sdlc-tdd",
            "plan_locked", "execution_prepared", "tests_red", "tests_ready",
            "phase2_ready", "a", "a" * 69,
        ):
            with self.subTest(token=token):
                selected = self.run / "phase/SLICE-001"
                history = {
                    path: path.read_bytes()
                    for path in selected.rglob("*.json")
                    if path.name not in {"publication.json", "current-state.json", "fingerprints.json", "latest.json"}
                }
                old, value = self.change("SLICE-001", current_phase=token)
                result = phase.publish(self.run, "SLICE-001", value, {"plan": "b" * 64},
                                       expected_sha256=digest(old), session="fixture")
                self.assertEqual(result, value)
                self.assertEqual(phase.current(self.run, "SLICE-001"), value)
                self.assertEqual(history, {path: path.read_bytes() for path in history})
                self.assertEqual(phase.current(self.run, "SLICE-002"), sibling)
                self.assertEqual((self.run / "current-state.json").read_bytes(), global_before)

    def test_invalid_phase_tokens_deny_before_publication(self):
        old = self.register()
        before = {path: path.read_bytes() for path in self.run.rglob("*.json")}
        for token in (
            None, False, 1, [], {}, "", "Align", "2ready", "_ready", "-ready",
            "align now", "align\n", "align\t", "align\0", "\N{ZERO WIDTH SPACE}align",
            "al\N{LATIN SMALL LETTER I WITH ACUTE}gn", "../align", "sdlc/align",
            "sdlc\\align", "align:next", "align.ready", "a" * 70,
        ):
            with self.subTest(token=token):
                _, value = self.change("SLICE-001", current_phase=token)
                with self.assertRaises(WorkflowError) as denied:
                    phase.publish(self.run, "SLICE-001", value, {}, expected_sha256=digest(old), session="fixture")
                self.assertEqual(denied.exception.code, "PHASE_STATE_INVALID")
                self.assertEqual(before, {path: path.read_bytes() for path in self.run.rglob("*.json")})
                self.assertEqual(phase.current(self.run, "SLICE-001"), old)

    def test_generic_phase_token_does_not_bypass_native_authority(self):
        old = self.register()
        _, value = self.change("SLICE-001", current_phase="align")
        before = {path: path.read_bytes() for path in self.run.rglob("*.json")}
        with mock.patch("workflow_objectives.authorize_coordinator",
                        side_effect=WorkflowError("COORDINATOR_FORBIDDEN", "foreign native session")) as authorize:
            with self.assertRaises(WorkflowError) as denied:
                phase.publish(self.run, "SLICE-001", value, {}, expected_sha256=digest(old), session="foreign")
            self.assertEqual(denied.exception.code, "COORDINATOR_FORBIDDEN")
            authorize.assert_called_once_with(self.run, "foreign", owner="agentic-sdlc")
        self.assertEqual(before, {path: path.read_bytes() for path in self.run.rglob("*.json")})
        self.assertEqual(phase.current(self.run, "SLICE-001"), old)

    def test_prerequisite_owner_denial_precedes_checkpoint_effects_and_replay(self):
        self.register()
        old, value = self.change("SLICE-001", current_phase="sdlc-implement-plan",
                                 next_recommended_skill="sdlc-implement-plan")
        before = {path: path.read_bytes() for path in self.run.rglob("*.json")}
        # This adapter test injects the owner's decision. Real receipt/graph
        # eligibility and ordinary task execution belong to the composed owner fixture.
        with mock.patch.object(phase, "_require_prerequisite_phase",
                               side_effect=WorkflowError("REPAIR_NOT_AUTHORIZED", "pending gate")) as require:
            with self.assertRaisesRegex(WorkflowError, "pending gate"):
                phase.publish(self.run, "SLICE-001", value, {}, expected_sha256=digest(old), session="fixture")
            require.assert_called_once_with(self.run, "SLICE-001", value)
        self.assertEqual(before, {path: path.read_bytes() for path in self.run.rglob("*.json")})
        with mock.patch.object(phase, "_require_prerequisite_phase") as require:
            self.assertEqual(phase.publish(self.run, "SLICE-001", value, {},
                                          expected_sha256=digest(old), session="fixture"), value)
            require.assert_called_once_with(self.run, "SLICE-001", value)
        admitted = {path: path.read_bytes() for path in self.run.rglob("*.json")}
        with mock.patch.object(phase, "_require_prerequisite_phase",
                               side_effect=WorkflowError("REPAIR_NOT_AUTHORIZED", "interposed failure")):
            with self.assertRaisesRegex(WorkflowError, "interposed failure"):
                phase.publish(self.run, "SLICE-001", value, {}, expected_sha256=digest(old), session="fixture")
        self.assertEqual(admitted, {path: path.read_bytes() for path in self.run.rglob("*.json")})

    def test_siblings_do_not_share_state_or_overwrite_global(self):
        before = (self.run / "current-state.json").read_bytes()
        self.register()
        second = self.register("SLICE-002")
        other = {p: p.read_bytes() for p in (self.run / "phase/SLICE-002").rglob("*.json")}
        old, value = self.change("SLICE-001", status="blocked", blocked_reason="owned failure")
        phase.publish(self.run, "SLICE-001", value, {"plan": "b" * 64}, expected_sha256=digest(old), session="fixture")
        self.assertEqual(phase.current(self.run, "SLICE-002"), second)
        self.assertEqual(other, {p: p.read_bytes() for p in other})
        self.assertEqual((self.run / "current-state.json").read_bytes(), before)
        self.assertEqual(set(phase.inventory(self.run)), {"SLICE-001", "SLICE-002"})

    def test_explicit_selection_and_foreign_state_denied(self):
        self.register()
        for identity in ("../SLICE-001", "SLICE-002", "", 1):
            with self.subTest(identity=identity), self.assertRaises((WorkflowError, FileNotFoundError)):
                phase.current(self.run, identity)
        old, value = self.change("SLICE-001", current_execution="SLICE-002", current_phase="align")
        with self.assertRaises(WorkflowError):
            phase.publish(self.run, "SLICE-001", value, {}, expected_sha256=digest(old), session="fixture")
        self.assertEqual(phase.current(self.run, "SLICE-001"), old)

    def test_crash_at_each_projection_and_exact_replay(self):
        for cut in ("publication.json", "publications", "fingerprints.json", "current-state.json", "latest.json"):
            with self.subTest(cut=cut):
                execution = f"SLICE-{100 + len(phase.inventory(self.run)):03}"
                old = self.register(execution)
                _, value = self.change(execution, current_phase="align")
                original = phase.write
                seen = False

                def interrupted(path, content, **options):
                    nonlocal seen
                    if (path.name == cut or path.parent.name == cut) and not seen:
                        seen = True
                        raise RuntimeError("injected publication cut")
                    return original(path, content, **options)

                with mock.patch.object(phase, "write", side_effect=interrupted), self.assertRaises(RuntimeError):
                    phase.publish(self.run, execution, value, {"fixture": True}, expected_sha256=digest(old), session="fixture")
                if cut != "publication.json":
                    with self.assertRaises((WorkflowError, FileNotFoundError)):
                        phase.current(self.run, execution)
                result = phase.publish(self.run, execution, value, {"fixture": True}, expected_sha256=digest(old), session="fixture")
                self.assertEqual(result, value)
                self.assertEqual(phase.publish(self.run, execution, value, {"fixture": True}, expected_sha256=digest(old), session="fixture"), value)
                self.assertEqual(len(list((self.run / "phase" / execution / "publications").glob("*.json"))), 1)

    def test_old_replay_and_missing_history_cannot_rewind(self):
        first = self.register()
        _, second = self.change("SLICE-001")
        phase.publish(self.run, "SLICE-001", second, {}, expected_sha256=digest(first), session="fixture")
        _, third = self.change("SLICE-001")
        phase.publish(self.run, "SLICE-001", third, {}, expected_sha256=digest(second), session="fixture")
        with self.assertRaises(WorkflowError):
            phase.publish(self.run, "SLICE-001", second, {}, expected_sha256=digest(first), session="fixture")
        pointer = read(self.run / "phase/SLICE-001/checkpoints/latest.json")
        (self.run / pointer["path"]).unlink()
        with self.assertRaises(FileNotFoundError):
            phase.current(self.run, "SLICE-001")

    def test_registration_cannot_relabel_active_legacy_execution(self):
        write(self.run / "execution/SLICE-000/coordinator.json", {"status": "waves_running"})
        with self.assertRaises(WorkflowError):
            self.register()
        self.assertFalse((self.run / "phase/index.json").exists())
        write(self.run / "execution/SLICE-000/coordinator.json", {"status": "done"})
        self.register()

    def test_missing_index_cannot_hide_siblings(self):
        self.register()
        self.register("SLICE-002")
        (self.run / "phase/index.json").unlink()
        before = {p: p.read_bytes() for p in (self.run / "phase").rglob("*.json")}
        with self.assertRaises(WorkflowError):
            phase.inventory(self.run)
        with self.assertRaises(WorkflowError):
            self.register("SLICE-003")
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_missing_publication_pointer_does_not_mean_initial_state(self):
        old = self.register()
        _, value = self.change("SLICE-001")
        phase.publish(self.run, "SLICE-001", value, {}, expected_sha256=digest(old), session="fixture")
        (self.run / "phase/SLICE-001/publication.json").unlink()
        with self.assertRaises(WorkflowError):
            phase.current(self.run, "SLICE-001")

    def test_same_historical_identity_cannot_restart(self):
        for status in ("done", "deferred"):
            with self.subTest(status=status):
                write(self.run / "execution/SLICE-001/coordinator.json", {"status": status})
                with self.assertRaises(WorkflowError):
                    self.register()
                self.assertFalse((self.run / "phase/index.json").exists())

    def test_registration_crash_replays_only_selected_identity(self):
        original = phase.write
        def interrupted(path, value, **options):
            if path.name == "registration.json":
                raise RuntimeError("injected registration cut")
            return original(path, value, **options)
        with mock.patch.object(phase, "write", side_effect=interrupted), self.assertRaises(RuntimeError):
            self.register()
        self.assertEqual(self.register()["checkpoint_id"], "checkpoint-0001")

    def test_oversized_and_completion_without_delivery_denied(self):
        old = self.register()
        _, value = self.change("SLICE-001")
        with self.assertRaises(WorkflowError):
            phase.publish(self.run, "SLICE-001", value, {"content": "x" * (4 * 1024 * 1024)}, expected_sha256=digest(old), session="fixture")
        with self.assertRaises(WorkflowError):
            phase.publish(self.run, "SLICE-001", {**value, "status": "complete"}, {}, expected_sha256=digest(old), session="fixture")
        self.assertEqual(phase.current(self.run, "SLICE-001"), old)


if __name__ == "__main__":
    unittest.main()
