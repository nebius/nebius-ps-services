"""Real paired publications from a catalog with no workflow or SDLC source."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from contextvars import ContextVar
from types import SimpleNamespace

from project_specs_lib import contracts, ownership, transaction
import test_project_specs_transaction as transaction_fixtures

DRIVER = """
import importlib.abc, json, sys
class NoWorkflow(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(('workflow_', 'local_workflow', 'sqlite3', 'lib.sdlc')):
            raise ImportError('workflow dependency unavailable: ' + fullname)
sys.meta_path.insert(0, NoWorkflow())
from pathlib import Path
from project_specs_lib.transaction import publish_spec_pair
from project_specs_lib.contracts import ProjectSpecError
request=json.loads(Path(sys.argv[1]).read_text())
project=Path(request.pop('project'))
for key in ('requirements_candidate','design_candidate'):
    request[key]=Path(request[key]).read_bytes()
try:
    result=publish_spec_pair(project,**request)
except ProjectSpecError as error:
    print(json.dumps({'status':'blocked','code':error.code,'error':str(error)}))
    sys.exit(2)
print(json.dumps({'status':'published','receipt':result,'engine_modules':[
    name for name in sys.modules if name.startswith(('workflow_', 'local_workflow', 'sqlite3'))]}))
"""


def isolated_publish(root: Path, project: Path, requirements: bytes, design: bytes, **options):
    """Only generic support and the actual spec-owner source enter this catalog."""
    catalog = root / "neutral-catalog"
    source = Path(__file__).resolve().parents[2]
    scripts = catalog / "maintain-project-specs/scripts"
    if not catalog.exists():
        shutil.copytree(source / "maintain-project-specs/scripts", scripts,
                        ignore=shutil.ignore_patterns("__pycache__"))
        support = catalog / "global-context-management/scripts"
        support.mkdir(parents=True)
        for name in ("trusted_runtime.py", "agent_runtime.py", "git_environment.py",
                     "hook_runtime.py", "task_state_permissions.py"):
            shutil.copy2(source / "global-context-management/scripts" / name, support / name)
    request = {"project": str(project), **options}
    for name, data in (("requirements_candidate", requirements), ("design_candidate", design)):
        path = root / (name + ".md")
        path.write_bytes(data)
        request[name] = str(path)
    request_path = root / "ordinary-publication.json"
    request_path.write_text(json.dumps(request))
    result = subprocess.run([sys.executable, "-B", "-S", "-c", DRIVER, str(request_path)],
                            cwd=root, env={**os.environ, "PYTHONPATH": str(scripts)},
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    if not result.stdout:
        raise AssertionError(result.stderr)
    return result.returncode, json.loads(result.stdout)


class IndependentPublicationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = transaction_fixtures.ProjectSpecTransactionTestCase()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.project = self.fixture.project
        self.root = Path(tempfile.mkdtemp(prefix="ordinary-spec-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.root)

    def publish(self, **changes):
        arguments = {
            "expected_git_head": contracts._run_git(self.project, "rev-parse", "HEAD"),
            "expected_requirements_sha256": contracts.digest(self.fixture.old_requirements),
            "expected_design_sha256": contracts.digest(self.fixture.old_design),
            "operation_id": "independent-publication",
        }
        arguments.update(changes)
        return isolated_publish(self.root, self.project, self.fixture.candidate_requirements,
                                self.fixture.candidate_design, **arguments)

    def test_no_binding_publishes_without_workflow_source_or_sqlite(self):
        code, result = self.publish()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["engine_modules"], [])
        self.assertNotIn("workflow_identity", result["receipt"])

    def test_unrelated_registry_does_not_load_engine(self):
        path, _ = ownership.paths(self.project)
        path.parent.mkdir()
        (path.parent / ("a" * 64 + ".json")).write_text("unrelated")
        code, result = self.publish()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["engine_modules"], [])

    def test_active_binding_missing_engine_refuses_without_spec_writes(self):
        path, _ = ownership.paths(self.project)
        path.parent.mkdir()
        path.write_text(json.dumps({"schema": ownership.BINDING_SCHEMA, "owner": "agentic-sdlc",
                                   "run_dir": str(self.root / "active-run"), "execution_id": "SLICE-001",
                                   "selected_project": str(self.project)}))
        path.chmod(0o600)
        code, result = self.publish()
        self.assertEqual(code, 2)
        self.assertEqual(result["code"], "SPEC_CONFLICT")
        self.assertEqual((self.project / "docs/requirements.md").read_bytes(), self.fixture.old_requirements)

    def test_unknown_binding_and_old_grant_refuse(self):
        code, result = self.publish(expected_objective_sha256="a" * 64)
        self.assertEqual((code, result["code"]), (2, "SPEC_CONFLICT"))
        path, _ = ownership.paths(self.project)
        path.parent.mkdir()
        path.write_text('{"schema":"unknown"}')
        path.chmod(0o600)
        code, result = self.publish()
        self.assertEqual((code, result["code"]), (2, "SPEC_CONFLICT"))

    def test_candidate_without_binding_does_not_import_workflow(self):
        with mock.patch.dict(sys.modules, {"workflow_corrections": None}):
            self.assertIsNone(transaction._workflow_candidate(self.project, b"invalid", b"invalid"))

    def test_existing_workflow_custody_keeps_its_process_owner(self):
        custody = ContextVar("fixture-custody", default=None)
        adapter = mock.Mock(return_value="owned-result")
        owner = SimpleNamespace(_author_custody=custody, _git_completed=adapter)
        token = custody.set(object())
        try:
            with mock.patch.dict(sys.modules, {"workflow_process": owner}):
                self.assertEqual(contracts._owned_git(["git", "status"], timeout=20), "owned-result")
                adapter.assert_called_once_with(["git", "status"], timeout=20)
        finally:
            custody.reset(token)

    def test_new_binding_during_pair_publication_rolls_back(self):
        replace = transaction._replace_at
        def rebind(directory, name, value, expected):
            replace(directory, name, value, expected)
            path, _ = ownership.paths(self.project)
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps({"schema": ownership.BINDING_SCHEMA, "owner": "agentic-sdlc",
                                       "run_dir": str(self.root / "active-run"), "execution_id": "SLICE-001",
                                       "selected_project": str(self.project)}))
            path.chmod(0o600)
        with mock.patch.object(transaction, "_replace_at", side_effect=rebind):
            with self.assertRaises(contracts.ProjectSpecError):
                self.fixture.publish("rebind-during-pair")
        self.assertEqual((self.project / "docs/requirements.md").read_bytes(), self.fixture.old_requirements)
        self.assertEqual((self.project / "docs/design.md").read_bytes(), self.fixture.old_design)


if __name__ == "__main__":
    unittest.main()
