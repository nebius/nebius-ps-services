"""Logging records the decision's observation without rediscovering authority."""
import importlib.util
import io
import json
from pathlib import Path
import shlex
import tempfile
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


class CommitRecordHeredocTests(unittest.TestCase):
    home = Path("/tmp/agent-fixture").resolve()
    protected = str(home / "commit-transactions/task.json")
    note = "Next slot in ~107 minutes.\n"
    setup = "set -o pipefail; root=/tmp; script=$root/tool; "
    guarded = "umask 077; if ! grep -q 'state:v1' './note'; then "

    def decision(self, command, cwd=PATH.parent):
        payload = {"hook_event_name": "PreToolUse", "cwd": str(cwd),
                   "tool_name": "Bash", "tool_input": {"command": command}}
        with (
            mock.patch("agent_runtime.agent_home", return_value=self.home),
            mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")),
            mock.patch.object(policy, "local_context", return_value=None),
            mock.patch.object(policy, "load_active_state", return_value=(None, None, {}, None)),
            mock.patch.object(policy.sys, "stdin", io.StringIO(json.dumps(payload))),
            mock.patch.object(policy.sys, "stdout", io.StringIO()) as output,
        ):
            self.assertEqual(policy.main(), 0)
            return json.loads(output.getvalue() or "{}").get("hookSpecificOutput", {})

    def test_prose_does_not_trigger_named_home_lookup(self):
        for prefix, operator, tail in ((self.setup + self.guarded, ">", "fi"),
                                       (self.setup, ">>", ""), ("", ">>", "")):
            command = prefix + f"cat {operator} './note' <<'NOTE'\n" + self.note + "NOTE\n" + tail
            with self.subTest(prefix=prefix):
                self.assertEqual(self.decision(command), {})

    def test_guard_preserves_redirect_and_commands_after_note(self):
        for prefix, operator in (("", ">>"), (self.setup, ">>"), (self.setup + self.guarded, ">")):
            for tail_write in (True, False):
                target = "./note" if tail_write else self.protected
                command = prefix + f'cat {operator} "{target}" <<"NOTE"\n' + "Owner's update\nNOTE\n"
                if prefix.endswith("then "):
                    command += "fi\n"
                if tail_write:
                    command += "printf data > " + self.protected
                with self.subTest(prefix=prefix, tail_write=tail_write):
                    result = self.decision(command)
                    self.assertEqual(result.get("permissionDecision"), "deny")
                    self.assertIn("Commit control records", result["permissionDecisionReason"])

    def test_real_unknown_home_still_fails_closed_with_current_owner(self):
        command = self.setup + "cat >> './note' <<'NOTE'\n" + self.note + "NOTE\ntee ~missing/file"
        result = self.decision(command)
        self.assertEqual(result.get("permissionDecision"), "deny")
        self.assertIn("Worktree PreToolUse hook failed closed", result["permissionDecisionReason"])

    def test_short_redirect_names_still_resolve_symlinks(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("note", "-c", "my notes"):
                with self.subTest(name=name):
                    (Path(folder) / name).symlink_to(self.protected)
                    command = f"cat >>'{name}' <<'NOTE'\n" + self.note + "NOTE\n"
                    result = self.decision(command, folder)
                    self.assertIn("Commit control records", result.get("permissionDecisionReason", ""))

    def test_unproven_headers_never_hide_executable_text(self):
        for header in ("sh <<'END'", "printf x; cat > ./note <<'END'",
                       "env=`date`; cat > ./note <<'END'", "cat > ./note <<END",
                       "cat > ./note <<'END' | sh", "echo 'cat > ./note <<END'"):
            command = self.setup + header + "\nprintf data > " + self.protected + "\nEND\n"
            with self.subTest(header=header):
                self.assertEqual(self.decision(command).get("permissionDecision"), "deny")


class PythonLiteralPatternTests(unittest.TestCase):
    def reason(self, body):
        command = shlex.join(["python3", "-B", "-c", body])
        with mock.patch("agent_runtime.agent_home", return_value=Path("/tmp/agent-fixture").resolve()):
            return policy._commit_record_write_reason(command, PATH.parent)

    def test_markdown_fence_count_is_string_data_before_private_write(self):
        body = ("from pathlib import Path\n"
                "md = '# proposed contract\\n'\n"
                "assert md.count('~~~~') % 2 == 0 and md.endswith('\\n')\n"
                "Path('/tmp/draft-fixture.md').write_text(md)\n")
        with mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")):
            self.assertIsNone(self.reason(body))

    def test_literal_receiver_pattern_does_not_hide_protected_write(self):
        for receiver in ("'# contract'", "md"):
            body = ("md = '# contract'\n"
                    f"assert {receiver}.count('~~~~') == 0\n"
                    "Path('/tmp/agent-fixture/commit-transactions/task.json').write_text(md)\n")
            with self.subTest(receiver=receiver), \
                    mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")):
                self.assertIn("canonical transaction owner", self.reason(body))

    def test_unknown_receiver_and_rebindings_keep_path_screening(self):
        prefixes = ("md = unknown()\n", "md = '# contract'\nmd = unknown()\n",
                    "md = '# contract'\nmd += unknown()\n",
                    "md = '# contract'\ndel md\n",
                    "md = '# contract'\nimport foreign as md\n",
                    "md = '# contract'\nfrom foreign import *\n",
                    "md = '# contract'\nnamespace = globals()\n",
                    "md = '# contract'\ndef inner(md): return md\n",
                    "md = '# contract'\ndef md(): pass\n",
                    "md = '# contract'\nmatch unknown():\n case md: pass\n")
        for prefix in prefixes:
            body = prefix + "md.count('~~~~')\nPath('/tmp/draft-fixture.md').write_text('data')\n"
            with self.subTest(prefix=prefix), \
                    mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")), \
                    self.assertRaises(RuntimeError):
                self.reason(body)

    def test_real_unknown_home_target_remains_fail_closed(self):
        body = ("md = '# contract'\nassert md.count('~~~~') == 0\n"
                "Path('~unknown_account/file').expanduser().write_text(md)\n")
        with mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")), \
                self.assertRaises(RuntimeError):
            self.reason(body)

    def test_namespace_aliases_do_not_hide_protected_write_arguments(self):
        accesses = (
            "import builtins\nnamespace = builtins.globals()\n",
            "import builtins as b\nnamespace = b.globals()\n",
            "from builtins import globals as scope\nnamespace = scope()\n",
            "scope = globals\nnamespace = scope()\n",
            "import builtins\nscope = builtins.globals\nnamespace = scope()\n",
            "import builtins\nnamespace = getattr(builtins, 'globals')()\n",
            "import builtins\nnamespace = builtins.__dict__['globals']()\n",
        )
        for access in accesses:
            body = ("from pathlib import Path\n"
                    "class Writer:\n"
                    " def count(self, path): return Path(path).write_text('data')\n"
                    "md = '# contract'\n" + access +
                    "namespace['md'] = Writer()\n"
                    "md.count('/tmp/agent-fixture/commit-transactions/task.json')\n")
            with self.subTest(access=access):
                self.assertIn("canonical transaction owner", self.reason(body) or "")

    def test_resolvable_count_patterns_always_keep_protected_path_screening(self):
        for prefix, receiver in (("", "'# contract'"),
                                 ("md = '# contract'\n", "md"),
                                 ("import __main__\nmd = '# contract'\n"
                                  "__main__.md = Writer()\n", "md")):
            body = ("from pathlib import Path\n"
                    "class Writer:\n"
                    " def count(self, path): return Path(path).write_text('data')\n" +
                    prefix + receiver +
                    ".count('/tmp/agent-fixture/commit-transactions/task.json')\n")
            with self.subTest(receiver=receiver, prefix=prefix):
                self.assertIn("canonical transaction owner", self.reason(body) or "")


class PythonPrefixPatternTests(unittest.TestCase):
    reason = PythonLiteralPatternTests.reason
    def test_original_markdown_prefix_tuple_is_data_before_private_write(self):
        body = ("from pathlib import Path\n"
                "def headings(text):\n"
                " for line in text.splitlines():\n"
                "  if line.startswith(('```', '~~~')): continue\n"
                "Path('/tmp/draft-fixture.md').write_text('draft')\n")
        with mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")):
            self.assertIsNone(self.reason(body))

    def test_prefix_and_suffix_literal_data_with_dynamic_receivers(self):
        for method in ("startswith", "endswith"):
            for argument in ("'~~~'", "('```', '~~~')"):
                body = (f"line.{method}({argument})\n"
                        "Path('/tmp/draft-fixture.md').write_text('draft')\n")
                with self.subTest(method=method, argument=argument), \
                        mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")):
                    self.assertIsNone(self.reason(body))

    def test_prefix_literals_never_hide_resolvable_protected_paths(self):
        for method in ("startswith", "endswith"):
            for argument in ("'/tmp/agent-fixture/commit-transactions/task.json'",
                             "('~~~', '/tmp/agent-fixture/commit-transactions/task.json')",
                             "('~~~', '~fixture/commit-transactions/task.json')"):
                body = (f"unknown.{method}({argument})\n"
                        "Path('/tmp/draft-fixture.md').write_text('draft')\n")
                def home(name):
                    if name == "fixture":
                        return SimpleNamespace(pw_dir="/tmp/agent-fixture")
                    raise KeyError(name)
                with self.subTest(method=method, argument=argument), \
                        mock.patch("pwd.getpwnam", side_effect=home):
                    self.assertIn("canonical transaction owner", self.reason(body) or "")

    def test_real_unknown_home_write_still_denies_beside_prefix_data(self):
        for target in ("~~~", "~unknown_account/file"):
            body = ("line.startswith(('```', '~~~'))\n"
                    f"Path({target!r}).expanduser().write_text('draft')\n")
            with self.subTest(target=target), \
                    mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")), \
                    self.assertRaises(RuntimeError):
                self.reason(body)

    def test_unrecognized_prefix_call_shapes_remain_fail_closed(self):
        for call in ("line.startswith(prefix='~~~')", "line.startswith(['~~~'])",
                     "line.startswith(('~~~', *other))", "line.startswith(('~~~', 1))",
                     "line.startswith('~~~', start=0)", "line.custom('~~~')"):
            body = call + "\nPath('/tmp/draft-fixture.md').write_text('draft')\n"
            with self.subTest(call=call), \
                    mock.patch("pwd.getpwnam", side_effect=KeyError("unknown account")), \
                    self.assertRaises(RuntimeError):
                self.reason(body)

    def test_prefix_path_resolution_errors_other_than_unknown_home_propagate(self):
        body = "line.startswith('~~~')\nPath('/tmp/draft-fixture.md').write_text('draft')\n"
        with mock.patch("pwd.getpwnam", side_effect=OSError("probe failed")), \
                self.assertRaises(OSError):
            self.reason(body)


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
