"""Logging records the decision's observation without rediscovering authority."""
import importlib.util
import io
import json
from pathlib import Path
import shlex
from types import SimpleNamespace
import unittest
from unittest import mock

PATH = Path(__file__).resolve().parents[1] / "pre_tool_use_sdlc_policy.py"
SPEC = importlib.util.spec_from_file_location("policy_observation_test", PATH)
policy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(policy)


class PolicyObservationTests(unittest.TestCase):
    def test_fresh_lead_and_workers_select_procedures_without_legacy_phase_authority(self):
        with (
            mock.patch.object(policy, "local_context", return_value=None),
            mock.patch.object(policy, "load_active_state", return_value=(None, {}, {}, {})),
            mock.patch.object(policy, "append_jsonl") as append,
        ):
            for selected in ("research", "design", "code-review", "align"):
                payload = {"hook_event_name": "PreToolUse", "cwd": str(PATH.parent),
                           "tool_name": "Skill", "tool_input": {"skill": selected}}
                with self.subTest(selected=selected):
                    self.assertEqual(policy.evaluate(payload), {})
                    self.assertEqual(policy.evaluate({**payload, "is_subagent": True,
                                                      "agent_id": "fresh-worker"}), {})
            for selected in ("sdlc-commit", "sdlc-prepare-execution", "sdlc-auto-steering"):
                denied = policy.evaluate({"hook_event_name": "PreToolUse", "tool_name": "Skill",
                                          "tool_input": {"skill": selected}})
                self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
            append.assert_not_called()

    def test_retired_phase_is_denied_for_every_historical_role(self):
        active = SimpleNamespace(project_root=PATH.parent, project_id="project-test",
                                 run_id="run-test", history_dir=PATH.parent / "history",
                                 execution_role="worker", execution_identity_valid=True,
                                 execution_identity="SLICE-001")
        payload = {"hook_event_name": "PreToolUse", "cwd": str(PATH.parent),
                   "tool_name": "Skill", "tool_input": {"skill": "sdlc-create-plan"}}
        with (
            mock.patch.object(policy, "local_context", return_value=None),
            mock.patch.object(policy, "load_active_state", return_value=(active, {}, {}, {})),
            mock.patch.object(policy, "append_jsonl"),
        ):
            self.assertEqual(policy.evaluate(payload)["hookSpecificOutput"]["permissionDecision"], "deny")
            active.execution_role = "project"
            denied = policy.evaluate(payload)
            self.assertIn("retired", denied["hookSpecificOutput"]["permissionDecisionReason"].lower())

    def test_allow_and_deny_log_the_single_authority_observation(self):
        active = SimpleNamespace(project_root=PATH.parent, project_id="project-test",
                                 run_id="run-test", history_dir=PATH.parent / "history")
        payload = {"hook_event_name": "PreToolUse", "cwd": str(PATH.parent),
                   "session_id": "test", "tool_name": "mcp__example__read", "tool_input": {}}
        for reason in (None, "Blocked: forbidden operation"):
            with self.subTest(reason=reason), \
                    mock.patch.object(policy, "load_active_state", return_value=(active, None, {}, None)) as load, \
                    mock.patch.object(policy, "mcp_policy_reason", return_value=reason), \
                    mock.patch.object(policy, "append_jsonl") as append:
                result = policy.evaluate(payload)
                self.assertEqual(load.call_count, 1)
                self.assertEqual(append.call_args.args[1]["run_id"], active.run_id)
                self.assertEqual(append.call_args.args[1]["decision"], "deny" if reason else "allow")
                self.assertEqual(result.get("hookSpecificOutput", {}).get("permissionDecision"),
                                 "deny" if reason else None)

    def test_corrupt_state_is_denied_without_second_discovery(self):
        with mock.patch.object(policy, "local_context", return_value=None), \
                mock.patch.object(policy, "load_active_state", side_effect=json.JSONDecodeError("bad", "", 0)) as load, \
                mock.patch.object(policy, "append_jsonl") as append:
            result = policy.evaluate({"hook_event_name": "PreToolUse", "tool_name": "Bash"})
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertEqual(load.call_count, 1)
            append.assert_not_called()


class CommandPathTests(unittest.TestCase):
    command = ("python3 - <<'PY'\n"
               "text = '''owner's note > marker'''\n"
               "text = text.replace('status ~12:00UTC','## status ~12:05UTC');"
               "text=text.replace('Root','HQ')\nPY\n"
               "printf done > ./output.txt\n")

    def test_quoted_heredoc_prose_keeps_the_actual_redirect_target(self):
        with self.assertRaises(ValueError):
            shlex.split(self.command)
        paths = policy.extract_obvious_command_paths(self.command, PATH.parent)
        self.assertEqual(paths, [(PATH.parent / "output.txt").resolve()])

    def test_home_and_relative_operands_survive_shell_fallback(self):
        operands = "~ ~/note ~fixture ~fixture/note ./local ../peer /tmp/output dir/name"
        expected = [Path("~").expanduser().resolve(), Path("~/note").expanduser().resolve(),
                    PATH.parent.resolve(), (PATH.parent / "note").resolve(),
                    (PATH.parent / "local").resolve(), (PATH.parent / "../peer").resolve(),
                    Path("/tmp/output").resolve(), (PATH.parent / "dir/name").resolve()]
        for prefix in ("tee ", "cat <<'EOF'\nowner's note > marker\nEOF\ntee "):
            with self.subTest(fallback=prefix != "tee "), \
                    mock.patch("pwd.getpwnam", return_value=SimpleNamespace(pw_dir=str(PATH.parent))):
                self.assertEqual(policy.extract_obvious_command_paths(prefix + operands, PATH.parent), expected)

    def test_unknown_home_operands_remain_fail_closed(self):
        for target in ("~unknown_account", "~unknown_account/file"):
            for prefix in ("tee ", "cat <<'EOF'\nowner's note > marker\nEOF\ntee "):
                with self.subTest(target=target, fallback=prefix != "tee "), \
                        mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")):
                    with self.assertRaises(RuntimeError):
                        policy.extract_obvious_command_paths(prefix + target, PATH.parent)

    def test_heredoc_does_not_bypass_the_existing_write_target_guard(self):
        active = SimpleNamespace(project_root=PATH.parent, project_id="project-test",
                                 run_id="run-test", history_dir=PATH.parent / "history")
        payload = {"hook_event_name": "PreToolUse", "cwd": str(PATH.parent),
                   "session_id": "test", "tool_name": "Bash", "tool_input": {"command": self.command}}
        with mock.patch.object(policy, "load_active_state", return_value=(active, None, {}, None)), \
                mock.patch.object(policy, "git_policy_reason", return_value=None), \
                mock.patch.object(policy, "append_jsonl"), \
                mock.patch.object(policy, "validate_write_targets", return_value="Blocked: retained target guard") as guard:
            result = policy.evaluate(payload)
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertEqual(result["hookSpecificOutput"]["permissionDecisionReason"], "Blocked: retained target guard")
            guard.assert_called_once_with([(PATH.parent / "output.txt").resolve()], PATH.parent, active)

    def test_heredoc_prose_is_allowed_through_hook_main(self):
        active = SimpleNamespace(project_root=PATH.parent, project_id="project-test",
                                 run_id="run-test", history_dir=PATH.parent / "history")
        payload = {"hook_event_name": "PreToolUse", "cwd": str(PATH.parent),
                   "session_id": "test", "tool_name": "Bash", "tool_input": {"command": self.command}}
        with mock.patch.object(policy, "load_active_state", return_value=(active, None, {}, None)), \
                mock.patch.object(policy, "git_policy_reason", return_value=None), \
                mock.patch.object(policy, "append_jsonl"), \
                mock.patch.object(policy.sys, "stdin", io.StringIO(json.dumps(payload))), \
                mock.patch.object(policy.sys, "stdout", io.StringIO()) as output:
            self.assertEqual(policy.main(), 0)
            self.assertEqual(output.getvalue(), "")

    def test_unknown_home_target_denies_through_hook_main(self):
        active = SimpleNamespace(project_root=PATH.parent, project_id="project-test",
                                 run_id="run-test", history_dir=PATH.parent / "history")
        payload = {"hook_event_name": "PreToolUse", "cwd": str(PATH.parent),
                   "session_id": "test", "tool_name": "Bash",
                   "tool_input": {"command": "tee ~unknown_account/file"}}
        with mock.patch.object(policy, "load_active_state", return_value=(active, None, {}, None)), \
                mock.patch.object(policy, "git_policy_reason", return_value=None), \
                mock.patch.object(policy, "append_jsonl"), \
                mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")), \
                mock.patch.object(policy.sys, "stdin", io.StringIO(json.dumps(payload))), \
                mock.patch.object(policy.sys, "stdout", io.StringIO()) as output:
            self.assertEqual(policy.main(), 0)
            result = json.loads(output.getvalue())
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertIn("failed closed", result["hookSpecificOutput"]["permissionDecisionReason"])


class PythonHeredocCommentTests(unittest.TestCase):
    comment = ("# Small dependency hashes are independently checked now; the ~100MB tool "
               "is an explicit launch prerequisite.")

    @staticmethod
    def project(command):
        return policy.extract_obvious_command_paths.__globals__["_python_heredoc_path_projection"](command)[0]

    def test_original_comment_normal_and_fallback_keep_actual_targets(self):
        for body, fallback in (("print('ok')\n", False),
                               ("text = '''owner's note > marker'''\n", True)):
            command = "python3 -B - <<'PY'\n" + self.comment + "\n" + body + "PY\nprintf done > ./output.txt\n"
            with self.subTest(fallback=fallback):
                if fallback:
                    with self.assertRaises(ValueError):
                        shlex.split(command)
                else:
                    shlex.split(command)
                with mock.patch("pwd.getpwnam", side_effect=AssertionError("comment became a home operand")):
                    self.assertEqual(policy.extract_obvious_command_paths(command, PATH.parent),
                                     [(PATH.parent / "output.txt").resolve()])

    def test_projection_changes_only_comment_spans(self):
        for quote, ending in (("'", "\n"), ('"', "\r\n")):
            comment = "# ~100MB is prose"
            body = "é = '# literal ~kept/path'; value = 1 " + comment + ending
            body += 'text = """# quoted ~kept/other"""' + ending
            header = "/opt/python3.12 -B -u - <<" + quote + "PY" + quote + ending
            tail = "PY" + ending + "tee ~/actual#destination" + ending
            command = header + body + tail
            with self.subTest(quote=quote, ending=repr(ending)):
                self.assertEqual(self.project(command), header + body.replace(comment, " " * len(comment)) + tail)
                self.assertEqual(len(self.project(command)), len(command))

    def test_python_string_destination_and_write_are_not_removed(self):
        body = ("from pathlib import Path\n"
                "destination = '~/actual#destination'\n"
                "Path(destination).write_text('# literal ~word/path')\n")
        command = "python3 - <<'PY'\n" + self.comment + "\n" + body + "PY\n"
        projected = self.project(command)
        self.assertIn(body, projected)
        self.assertIn(Path("~/actual#destination").expanduser().resolve(),
                      policy.extract_obvious_command_paths(command, PATH.parent))
        self.assertEqual(policy.extract_obvious_command_paths(command, PATH.parent),
                         policy.extract_obvious_command_paths(command.replace(self.comment, ""), PATH.parent))

    def test_real_home_operands_survive_after_the_delimiter(self):
        operands = "~ ~/note ~fixture ~fixture/note ./local ../peer /tmp/output dir/name"
        command = "python3 - <<'PY'\n" + self.comment + "\npass\nPY\ntee " + operands
        with mock.patch("pwd.getpwnam", return_value=SimpleNamespace(pw_dir=str(PATH.parent))):
            self.assertEqual(policy.extract_obvious_command_paths(command, PATH.parent),
                             policy.extract_obvious_command_paths("tee " + operands, PATH.parent))

    def test_unknown_home_string_or_following_shell_still_denies(self):
        for body, tail in (("target = '~unknown_account/file'\n", ""),
                           ("pass\n", "tee ~unknown_account/file\n")):
            command = "python3 - <<'PY'\n" + self.comment + "\n" + body + "PY\n" + tail
            with self.subTest(body=body, tail=tail), \
                    mock.patch("pwd.getpwnam", side_effect=KeyError("unknown fixture account")), \
                    self.assertRaises(RuntimeError):
                policy.extract_obvious_command_paths(command, PATH.parent)

    def test_unsupported_recognized_headers_deny_without_projection(self):
        headers = ("python3 - <<PY\n", "python3 - <<-'PY'\n",
                   "python3 - <<'PY' > ./output.txt\n", "python3 - <<'PY'; tee ./output.txt\n",
                   "python3 - <<'PY' <<'OTHER'\n", "python3 - <<'PY'")
        for header in headers:
            with self.subTest(header=header), self.assertRaises(ValueError):
                self.project(header + self.comment + "\npass\nPY\n")

    def test_other_shell_contexts_receive_no_comment_exemption(self):
        commands = ("cat <<'PY'\n" + self.comment + "\nPY\n",
                    "printf '%s' '\npython3 - <<\"PY\"\n" + self.comment + "\nPY\n'\n",
                    "echo prefix\npython3 - <<'PY'\n" + self.comment + "\nPY\n",
                    "python3 -c 'value = \"- <<PY\"'\n")
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.project(command), command)

    def test_malformed_or_unclosed_body_denies(self):
        commands = ("python3 - <<'PY'\n" + self.comment + "\npass\n",
                    "python3 - <<'PY'\n" + self.comment + "\nif:\nPY\n",
                    "python3 - <<'PY'\ntext = '''unterminated\n" + self.comment + "\nPY\n",
                    "python3 - <<'PY'\n" + "#" * (1024 * 1024 + 1) + "\nPY\n")
        for command in commands:
            with self.subTest(length=len(command)), self.assertRaises(ValueError):
                self.project(command)

    def test_comment_projection_preserves_target_callback_denial(self):
        # The callback is a declared seam: production currently allows paths.
        active = SimpleNamespace(project_root=PATH.parent, project_id="project-test",
                                 run_id="run-test", history_dir=PATH.parent / "history")
        command = "python3 -B - <<'PY'\n" + self.comment + "\npass\nPY\nprintf done > ./output.txt\n"
        payload = {"hook_event_name": "PreToolUse", "cwd": str(PATH.parent), "session_id": "test",
                   "tool_name": "Bash", "tool_input": {"command": command}}
        with mock.patch.object(policy, "load_active_state", return_value=(active, None, {}, None)), \
                mock.patch.object(policy, "git_policy_reason", return_value=None), \
                mock.patch.object(policy, "append_jsonl"), \
                mock.patch.object(policy, "validate_write_targets", return_value="Blocked: retained callback") as guard:
            result = policy.evaluate(payload)
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
            guard.assert_called_once_with([(PATH.parent / "output.txt").resolve()], PATH.parent, active)

    def test_original_comment_passes_hook_main_without_executing_command(self):
        active = SimpleNamespace(project_root=PATH.parent, project_id="project-test",
                                 run_id="run-test", history_dir=PATH.parent / "history")
        command = "python3 -B - <<'PY'\n" + self.comment + "\npass\nPY\nprintf done > ./output.txt\n"
        payload = {"hook_event_name": "PreToolUse", "cwd": str(PATH.parent), "session_id": "test",
                   "tool_name": "Bash", "tool_input": {"command": command}}
        with mock.patch.object(policy, "load_active_state", return_value=(active, None, {}, None)), \
                mock.patch.object(policy, "git_policy_reason", return_value=None), \
                mock.patch.object(policy, "append_jsonl"), \
                mock.patch.object(policy.sys, "stdin", io.StringIO(json.dumps(payload))), \
                mock.patch.object(policy.sys, "stdout", io.StringIO()) as output:
            self.assertEqual(policy.main(), 0)
            self.assertEqual(output.getvalue(), "")


class PythonHeredocLiteralTests(unittest.TestCase):
    @staticmethod
    def command(body, tail=""):
        return "python3 -B - <<'PY'\n" + body + "PY\n" + tail

    def test_diagnostic_in_multiline_data_is_atomic_in_normal_and_fallback_modes(self):
        body = "text = '''# Rolling checkpoint\nOriginal diagnostic '" + PythonHeredocCommentTests.comment + "'\n'''\n"
        for suffix, fallback in (("", False), ("note = '''owner's note'''\n", True)):
            command = self.command(body + suffix, "printf done > ./output.txt\n")
            projected = PythonHeredocCommentTests.project(command)
            with self.subTest(fallback=fallback):
                if fallback:
                    with self.assertRaises(ValueError):
                        shlex.split(projected)
                else:
                    shlex.split(projected)
                with mock.patch("pwd.getpwnam", side_effect=AssertionError("data fragment became a home operand")):
                    self.assertEqual(policy.extract_obvious_command_paths(command, PATH.parent),
                                     [(PATH.parent / "output.txt").resolve()])

    def test_complete_literal_values_keep_unicode_and_multiple_paths(self):
        body = "é = '''~/literal\nwith # and tilde ~inside'''\nother = r'''./second\npath'''\n"
        command = self.command(body, "tee ./after\n")
        self.assertEqual(policy.extract_obvious_command_paths(command, PATH.parent),
                         [Path("~/literal\nwith # and tilde ~inside").expanduser().resolve(),
                          (PATH.parent / "./second\npath").resolve(), (PATH.parent / "after").resolve()])

    def test_unknown_home_multiline_literal_still_denies_in_both_modes(self):
        for suffix in ("", "note = '''owner's note'''\n"):
            with self.subTest(fallback=bool(suffix)), \
                    mock.patch("pwd.getpwnam", side_effect=KeyError("unknown fixture account")), \
                    self.assertRaises(RuntimeError):
                policy.extract_obvious_command_paths(self.command("target = '''~unknown_account/path\nname'''\n" + suffix), PATH.parent)

    def test_literal_option_text_never_skips_a_following_path(self):
        body = "text = '''-c\ntext'''\n"
        self.assertEqual(policy.extract_obvious_command_paths(self.command(body, "./after\n"), PATH.parent),
                         [(PATH.parent / "after").resolve()])

    def test_preexisting_option_skip_cannot_consume_literal_or_following_path(self):
        # Valid Python syntax only; this expression is never executed.
        body = "-c\n'''~/literal\npath'''\n"
        self.assertEqual(policy.extract_obvious_command_paths(self.command(body, "./after\n"), PATH.parent),
                         [Path("~/literal\npath").expanduser().resolve(), (PATH.parent / "after").resolve()])

    def test_marker_collision_and_lost_whole_token_boundary_deny(self):
        with self.assertRaises(ValueError):
            policy.extract_obvious_command_paths(self.command("text = '''data\nmore'''\n", "echo __sdlc_python_literal_0__\n"), PATH.parent)
        # A declared lexer seam proves any merged, missing or duplicate marker
        # rejects instead of silently dropping the authenticated literal.
        for tokens in (["prefix__sdlc_python_literal_0__"], [],
                       ["__sdlc_python_literal_0__", "__sdlc_python_literal_0__"]):
            with self.subTest(tokens=tokens), mock.patch.object(shlex, "split", return_value=tokens), self.assertRaises(ValueError):
                policy.extract_obvious_command_paths(self.command("text = '''data\nmore'''\n"), PATH.parent)

    def test_combined_bytes_and_dynamic_multiline_literals_deny(self):
        bodies = ("text = ('''data\nmore''' 'suffix')\n", "text = b'''data\nmore'''\n",
                  "text = f'''data\n{1}'''\n", "text = f'''data\nmore'''\n")
        for body in bodies:
            with self.subTest(body=body), self.assertRaises(ValueError):
                policy.extract_obvious_command_paths(self.command(body), PATH.parent)

    def test_only_utf8_source_encoding_is_projected(self):
        for cookie in ("# coding: utf-8\n", "# coding: UTF_8\n", "#!/usr/bin/python3\n# coding: utf-8\n"):
            with self.subTest(cookie=cookie):
                self.assertEqual(policy.extract_obvious_command_paths(self.command(cookie + "# ~100MB\npass\n"), PATH.parent), [])
        for cookie in ("# coding: utf-7\n# +AAo-destination = '~unknown_account/file'\n",
                       "# coding: latin-1\npass\n", "# coding: unavailable-encoding\npass\n", "\ufeffpass\n"):
            with self.subTest(cookie=cookie), self.assertRaises(ValueError):
                policy.extract_obvious_command_paths(self.command(cookie), PATH.parent)

    def test_other_guards_receive_original_literal_and_shell_text(self):
        command = self.command("text = '''# diagnostic\n~100MB is described here'''\n", "tee ./after\n")
        active = SimpleNamespace(project_root=PATH.parent, project_id="project-test",
                                 run_id="run-test", history_dir=PATH.parent / "history")
        payload = {"hook_event_name": "PreToolUse", "cwd": str(PATH.parent), "session_id": "test",
                   "tool_name": "Bash", "tool_input": {"command": command}}
        with mock.patch.object(policy, "load_active_state", return_value=(active, None, {}, None)), \
                mock.patch.object(policy, "git_policy_reason", return_value=None) as git, \
                mock.patch.object(policy, "dangerous_shell_reason", return_value=None) as danger, \
                mock.patch.object(policy, "append_jsonl"):
            self.assertEqual(policy.evaluate(payload), {})
            self.assertEqual(danger.call_args.args[0], command)
            self.assertIn(command, git.call_args.args)


if __name__ == "__main__":
    unittest.main()
