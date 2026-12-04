"""Retired skills never gain hook admission or trigger background continuation."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from test_local_workflow_hooks import PRE, STOP


class RetiredWorkflowHookTests(unittest.TestCase):
    def test_stop_never_reads_or_resumes_archived_run(self):
        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch.object(STOP, "local_context", return_value=None), \
                mock.patch.object(STOP, "load_active_run", create=True,
                                  side_effect=AssertionError("archived run read")):
            self.assertEqual(STOP.evaluate({"hook_event_name": "Stop",
                                           "cwd": str(Path(temporary).resolve())}), {"continue": True})

    def test_retired_skill_is_denied_before_context_or_legacy_discovery(self):
        for name in ("sdlc-start", "skills:sdlc-create-plan", "sdlc-workflow-test"):
            with self.subTest(name=name), \
                    mock.patch.object(PRE, "local_context", side_effect=AssertionError("context read")), \
                    mock.patch.object(PRE, "load_active_state", side_effect=AssertionError("archived read")):
                result = PRE.evaluate({"hook_event_name": "PreToolUse", "tool_name": "Skill",
                                       "tool_input": {"skill": name}})
                self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertIn("retired", result["hookSpecificOutput"]["permissionDecisionReason"].lower())

    def test_ordinary_skills_keep_existing_local_permission_boundary(self):
        from types import SimpleNamespace
        context = SimpleNamespace(role="worker", procedures=(), quiescent=False)
        with mock.patch.object(PRE, "local_context", return_value=context):
            for name in ("research", "design", "code-review", "align", "linter"):
                self.assertEqual(PRE.evaluate({"hook_event_name": "PreToolUse",
                                               "tool_name": "Skill", "tool_input": {"skill": name}}), {})


if __name__ == "__main__":
    unittest.main()
