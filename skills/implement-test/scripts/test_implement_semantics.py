#!/usr/bin/env python3

import hashlib
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import implement_semantics as semantics

from implement_semantics import (
    APPLICATION_KEYS,
    ORCHESTRATION_KEYS,
    _dependency_contract_errors,
    validate_results,
)


def manifest(generation: str, digest: str, status: str = "PARTIAL") -> dict:
    return {
        "schema": "implement-test/live-results-v3",
        "generation_id": generation,
        "status": status,
        "project_head": "a" * 40,
        "orchestration": {key: True for key in ORCHESTRATION_KEYS},
        "application": {key: True for key in APPLICATION_KEYS},
        "artifacts": {
            "browser": None,
            "application": {
                "path": "evidence/application.json",
                "sha256": digest,
            }
        },
    }


def application(generation: str) -> dict:
    task = {"id": 7, "title": "Verifier task", "completed": True}
    return {
        "schema": "implement-test/application-evidence-v1",
        "generation_id": generation,
        "services": ["api", "db", "frontend"],
        "web_port": 49152,
        "frontend_body_sha256": "b" * 64,
        "created_task": task,
        "database_task": task,
        "persisted_after_restart": True,
    }


class SemanticsTests(unittest.TestCase):
    def test_project_graph_preserves_sequential_batches_and_local_task_identity(self):
        tiers = [{"id": str(index), "depends_on": [], "write_paths": [path + "/**"]}
                 for index, path in enumerate(("app/frontend", "app/api", "app/database"))]
        project = {"runs": [
            {"run": {"run_id": "first", "plan": {"tasks": tiers}}},
            {"run": {"run_id": "second", "plan": {"tasks": [
                {"id": "0", "depends_on": [], "write_paths": ["compose.yaml"]}]}}}]}
        joined = semantics._project_tasks(project)
        self.assertEqual(_dependency_contract_errors(joined), [])
        self.assertEqual(joined[-1]["depends_on"], ["first:0", "first:1", "first:2"])
        self.assertEqual(joined[-1]["id"], "second:0")
        # Serially delivered tiers cannot stand in for the required independent wave.
        serial = {"runs": [{"run": {"run_id": str(index), "plan": {"tasks": [task]}}}
                           for index, task in enumerate(tiers)]}
        self.assertIn("each tier requires one independent owner",
                      _dependency_contract_errors(semantics._project_tasks(serial)))

    def test_orchestration_checks_final_batch_manifest_and_every_batch_budget(self):
        import implement_observation
        import public_workflow_trial
        from local_workflow import workspace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            project, run_dir = root / 'project', root / 'home/local-workflows/runs/first'
            project.mkdir()
            origin = root / 'origin.git'
            origin.mkdir()
            tiers = [{"id": str(index), "depends_on": [], "write_paths": [path + "/**"]}
                     for index, path in enumerate(("app/frontend", "app/api", "app/database"))]
            integration = {"id": "integration", "depends_on": [], "write_paths": ["compose.yaml"]}
            def batch(identity, tasks, manifest):
                return {"run": {"run_id": identity, "max_workers": 2, "plan": {"tasks": tasks}},
                        "plan_sha256": identity, "operations": [{"kind": "delivery", "created_at": 1,
                            "payload": {"prepared": {"candidate_manifest": manifest}}}]}
            observed = {"config": {"project_root": str(project / 'project-a'), "max_workers": 2},
                        "run_dirs": [run_dir, run_dir.parent / 'second'],
                        "runs": [batch('first', tiers, {'old': True}), batch('second', [integration], {'final': True})]}
            def git(_project, *args):
                return {'rev-parse': 'head', 'status': '', 'remote': str(origin)}[args[0]]
            with (patch.object(implement_observation, 'read', return_value={'project_dir': str(root / 'objective')}),
                  patch.object(implement_observation, 'project_completed', return_value=observed),
                  patch.object(public_workflow_trial, 'validate_receipt') as receipt,
                  patch.object(public_workflow_trial, 'validate_projects'),
                  patch.object(workspace, '_source_scan', return_value=({'final': True}, {})) as scan,
                  patch.object(semantics, '_git', side_effect=git)):
                scripts = Path(semantics.__file__).resolve().parents[2] / 'worktree/scripts'
                args = project, run_dir, scripts, root / 'public-invocations.json', 'head'
                self.assertEqual(semantics._validate_orchestration(*args), [])
                self.assertEqual(receipt.call_args.args[-1], 'first')
                scan.return_value = ({'old': True}, {})
                self.assertTrue(semantics._validate_orchestration(*args))
                scan.return_value = ({'final': True}, {})
                observed['runs'][-1]['run']['max_workers'] = 3
                self.assertTrue(semantics._validate_orchestration(*args))

    def test_dependency_graph_requires_disjoint_tiers_and_all_prerequisites(self):
        tasks = [{"id": str(index), "depends_on": [], "write_paths": [path + "/**"]}
                 for index, path in enumerate(("app/frontend", "app/api", "app/database"))]
        tasks.append({"id": "integration", "depends_on": ["0", "1", "2"], "write_paths": ["compose.yaml"]})
        self.assertEqual(_dependency_contract_errors(tasks), [])
        tasks[-1]["depends_on"] = ["0"]
        self.assertIn("compose integration must depend on all tier owners", _dependency_contract_errors(tasks))
        tasks[1]["write_paths"].append("app/frontend/**")
        self.assertIn("independent tier write paths overlap", _dependency_contract_errors(tasks))

    def write_evidence(self, run: Path, generation: str) -> tuple[Path, str]:
        evidence = run / "evidence"
        evidence.mkdir()
        artifact = evidence / "application.json"
        artifact.write_text(
            json.dumps(application(generation), sort_keys=True), encoding="utf-8"
        )
        return evidence, hashlib.sha256(artifact.read_bytes()).hexdigest()

    def test_valid_partial_requires_structured_digest_bound_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            generation = str(uuid.uuid4())
            evidence, digest = self.write_evidence(Path(temp), generation)
            self.assertEqual(
                validate_results(manifest(generation, digest), evidence, generation), []
            )

    def test_pass_requires_direct_orchestration_roots(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            generation = str(uuid.uuid4())
            evidence, digest = self.write_evidence(Path(temp), generation)
            errors = validate_results(
                manifest(generation, digest, "PASS"), evidence, generation
            )
            self.assertIn(
                "PASS requires direct project and orchestration state validation",
                errors,
            )

    def test_rejects_self_attested_empty_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            generation = str(uuid.uuid4())
            evidence = Path(temp) / "evidence"
            evidence.mkdir()
            artifact = evidence / "application.json"
            artifact.write_text("{}", encoding="utf-8")
            digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
            errors = validate_results(
                manifest(generation, digest), evidence, generation
            )
            self.assertIn("application evidence has an invalid shape", errors)

    def test_rejects_digest_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            generation = str(uuid.uuid4())
            evidence, _digest = self.write_evidence(Path(temp), generation)
            errors = validate_results(
                manifest(generation, "0" * 64), evidence, generation
            )
            self.assertIn("application artifact digest does not match", errors)

    def test_pass_accepts_helper_bound_application_and_canonical_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            generation = str(uuid.uuid4())
            evidence, digest = self.write_evidence(root, generation)
            project = root / "project"
            run_dir = root / "run"
            scripts = root / "scripts"
            for directory in (project, run_dir, scripts):
                directory.mkdir()
            prompt = root / "prompt.md"
            prompt.write_text("managed\n", encoding="utf-8")
            lifecycle = root / "lifecycle.json"
            lifecycle.write_text(
                json.dumps(
                    {
                        "owner": "implement-test",
                        "generation_id": generation,
                        "live_started": True,
                        "web_port": 49152,
                        "application_evidence_sha256": digest,
                        "browser_evidence_sha256": "b" * 64,
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(semantics, "_validate_orchestration", return_value=[]), patch(
                "implement_catalog.validate"
            ), patch("implement_browser.validate") as browser_check:
                data = manifest(generation, digest, "PASS")
                data["artifacts"]["browser"] = {"path": "evidence/browser.json", "sha256": "b" * 64}
                errors = validate_results(
                    data,
                    evidence,
                    generation,
                    project_root=project,
                    run_dir=run_dir,
                    workflow_scripts=scripts,
                    invocation_receipt=prompt,
                    lifecycle_state=lifecycle,
                )
            self.assertEqual(errors, [])
            browser_check.assert_called_once()


if __name__ == "__main__":
    unittest.main()
