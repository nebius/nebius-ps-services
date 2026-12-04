#!/usr/bin/env python3
"""Public invocation evidence, with fake native processes and private SQLite."""
import unittest
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from unittest import mock
import public_workflow_trial as trial
from public_workflow_trial import observe_event
from test_implement_observation import ProjectFixture


class ObservationTests(unittest.TestCase):
    def test_failed_native_project_is_not_downgraded_by_incomplete_peer(self):
        self.assertEqual(trial.combined_outcome([{"status": "FAIL"}, {"status": "PARTIAL"}]), "FAIL")
        self.assertEqual(trial.combined_outcome([{"status": "PASS"}, {"status": "PARTIAL"}]), "PARTIAL")
        self.assertEqual(trial.combined_outcome([{"status": "PASS"}, {"status": "PASS"}]), "PASS")

    def test_codex_launcher_allows_only_owned_git_and_private_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            project, home = root / 'project', root / 'private home'
            home.mkdir()
            project.mkdir()
            subprocess.run(['git', 'init', '-q', str(project)], check=True)
            command = trial.codex_command(project, home)
            self.assertNotIn('--sandbox', command)
            self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', command)
            overrides = [command[index + 1] for index, part in enumerate(command) if part == '-c']
            config = tomllib.loads('\n'.join(overrides))
            self.assertEqual(config['default_permissions'], 'implement-test')
            profile = config['permissions']['implement-test']
            self.assertEqual(profile['extends'], ':workspace')
            self.assertEqual(profile['filesystem'], {str(path): 'write' for path in (home, project, project / '.git', root / 'project-worktrees')})
            (home / 'config.toml').write_text('sandbox_mode = "workspace-write"\n')
            with self.assertRaisesRegex(ValueError, 'legacy sandbox'):
                trial.codex_command(project, home)

    def test_effective_permissions_reject_overrides_from_other_layers(self):
        project, home = Path('/owned/project'), Path('/owned/home')
        roots = (home, project, project / '.git', Path('/owned/project-worktrees'))
        self.enterContext(mock.patch.object(trial, 'permission_roots', return_value=roots))
        config = {'features': {'hooks': True}, 'default_permissions': 'implement-test', 'permissions': {
            'implement-test': {'extends': ':workspace',
                'filesystem': {str(path): 'write' for path in roots},
                'network': {'enabled': True}}}}
        trial.validate_codex_permissions(config, project, home)
        for legacy in ('read-only', 'workspace-write', 'danger-full-access'):
            with self.assertRaisesRegex(ValueError, 'legacy sandbox'):
                trial.validate_codex_permissions({**config, 'sandbox_mode': legacy}, project, home)
        config['permissions']['implement-test']['filesystem']['/unowned'] = 'write'
        with self.assertRaisesRegex(ValueError, 'scoped permission profile'):
            trial.validate_codex_permissions(config, project, home)

    def test_failed_native_commands_keep_only_allowlisted_diagnostics(self):
        event = {'type': 'item.completed', 'item': {
            'type': 'command_execution', 'exit_code': 1,
            'command': 'python3 /private/skill/workflow_local.py execute --secret value',
            'aggregated_output': '{"code":"UNSAFE_STATE","error":"private secret"}\nOperation not permitted',
        }}
        observed = observe_event(event, 'codex')
        self.assertEqual(observed['diagnostics'], {
            'failed_commands': 1, 'intake_command_mentions': 1,
            'codes': ['PERMISSION_DENIED', 'UNSAFE_STATE'],
        })
        for sensitive in ('/private', 'secret', 'value', 'Operation not permitted'):
            self.assertNotIn(sensitive, str(observed))
        event['item']['aggregated_output'] = '{"code":"PRIVATE_CUSTOM_VALUE"}'
        self.assertEqual(observe_event(event, 'codex')['diagnostics']['codes'], [])

    def test_completed_unbound_native_session_is_precisely_failed(self):
        native = {'exit_code': 0, 'completed': True, 'timed_out': False,
                  'observer_complete': True, 'cleanup_verified': True,
                  'forced_cleanup': False}
        self.assertEqual(trial.initial_failure(native, None), {
            'status': 'FAIL', 'reason': 'public native invocation completed without an accepted objective',
        })
        self.assertIsNone(trial.initial_failure(native, ('run', {}, {})))
        self.assertEqual(trial.initial_failure({**native, 'observer_complete': False}, None)['status'], 'PARTIAL')
        self.assertEqual(trial.initial_failure({**native, 'observer_complete': False, 'exit_code': 1}, None)['status'], 'FAIL')

    def native_stub(self, code, *, text='fixture', observation_interval=3):
        # Actual process/pipe tests with synthetic events, never native-agent proof.
        original = subprocess.Popen
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            with (mock.patch.object(trial.subprocess, 'Popen', side_effect=lambda command, **kwargs:
                                   original([sys.executable, '-c', code], **kwargs)),
                  mock.patch.object(trial, 'PROJECT_WAIT_SECONDS', 5),
                  mock.patch('builtins.print')):
                return trial.invoke_stream(root, root, 'claude', text, observation_interval)[0]

    def test_drains_buffered_completion_before_return(self):
        value = self.native_stub("import sys; sys.stdin.readline(); print('{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false}')")
        self.assertTrue(value['completed'])
        self.assertTrue(value['observer_complete'])
        self.assertTrue(value['cleanup_verified'])
        self.assertFalse(value['forced_cleanup'])

    def test_slow_stdin_and_silence_continue_across_observation_intervals(self):
        value = self.native_stub("import time,sys; time.sleep(.2); sys.stdin.readline(); print('{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":false}')",
                                 text='x'*128*1024, observation_interval=.05)
        self.assertFalse(value['timed_out'])
        self.assertFalse(value['forced_cleanup'])
        self.assertTrue(value['completed'])
        self.assertTrue(value['cleanup_verified'])
        self.assertGreaterEqual(value['elapsed_ms'], 200)

    def test_descendant_pipe_cannot_certify_clean_completion(self):
        value = self.native_stub("import os,time,sys; sys.stdin.readline(); child=os.fork(); time.sleep(30) if child == 0 else None", observation_interval=.05)
        self.assertFalse(value['timed_out'])
        self.assertTrue(value['forced_cleanup'])
        self.assertLess(value['elapsed_ms'], 10000)

    def test_agent_message_does_not_certify_completed_continuation(self):
        value = observe_event({'item':{'type':'agent_message','text':'ALREADY_COMPLETE was not reached'}}, 'codex')
        self.assertNotIn('already_complete', value)
        self.assertFalse(value['complete'])


    def test_public_continue_preserves_current_sqlite_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            fixture = ProjectFixture(root)
            fixture.finish()
            native = {"schema": "implement-test/native-invocation-v3", "exit_code": 0,
                      "completed": True, "timed_out": False, "observer_complete": True,
                      "cleanup_verified": True, "forced_cleanup": False, "samples": []}
            invocations = [({**native, "session_sha256": "1" * 64}, "first"),
                           ({**native, "session_sha256": "2" * 64}, "second")]
            original_discover = trial.observation.discover
            calls = 0
            def discover(*args):
                nonlocal calls
                calls += 1
                return None if calls == 1 else original_discover(*args)
            with mock.patch.object(trial, "invoke", side_effect=invocations) as invoked, mock.patch.object(
                    trial.observation, "discover", side_effect=discover):
                result = trial.run_project(fixture.project, fixture.home, "codex", "fixture", 30, root / "evidence")
            self.assertEqual(result["status"], "PASS")
            self.assertEqual(invoked.call_args_list[1].args[3], "$implement continue " + str(fixture.project))
            receipt = trial.read(root / "evidence/public-invocations.json")
            self.assertEqual(receipt["rerun_status"], "completed_unchanged")
            self.assertNotIn("objective_sha256", receipt)
            self.assertEqual(trial.validate_receipt(root / "evidence/public-invocations.json", fixture.run,
                             receipt["plan_sha256"])["observed_max_workers"], 0)
            terminal = root / "evidence/continuation-invocation.json"
            trial.write(terminal, {**trial.read(terminal), "forced_cleanup": True})
            with self.assertRaisesRegex(ValueError, "native invocation"):
                trial.validate_receipt(root / "evidence/public-invocations.json", fixture.run, receipt["plan_sha256"])

    def test_frozen_guard_blocks_initial_and_continuation_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            fixture = ProjectFixture(root)
            fixture.finish()
            native = {"exit_code": 0, "forced_cleanup": False, "observer_complete": True,
                      "cleanup_verified": True, "completed": True}
            for count in (0, 1):
                original_discover = trial.observation.discover
                calls = 0
                def discover(*args):
                    nonlocal calls
                    calls += 1
                    return None if calls == 1 else original_discover(*args)
                with mock.patch.object(trial, "invoke", return_value=(native, "fixture")) as invoke, mock.patch.object(
                        trial.observation, "discover", side_effect=discover):
                    guard = mock.Mock(side_effect=[None] * count + [ValueError("catalog drift")])
                    with self.assertRaisesRegex(ValueError, "catalog drift"):
                        trial.run_project(fixture.project, fixture.home, "codex", "objective", 30,
                                          root / str(count), verify_frozen=guard)
                    self.assertEqual(invoke.call_count, count)

    def test_current_shared_capacity_limit_and_missing_observation(self):
        valid = {"shared_admitted": ["a", "b"], "shared_workers": 8}
        trial.validate_shared_capacity([valid], [["a"], ["b"]])
        trial.validate_shared_capacity([valid], [["earlier-a", "a"], ["b", "later-b"]])
        for invalid in (True, -1, 9, 1.0, "1"):
            with self.assertRaisesRegex(ValueError, "capacity proof"):
                trial.validate_shared_capacity([{**valid, "shared_workers": invalid}], [["a"], ["b"]])
        with self.assertRaises(trial.observation.ObservationIncomplete):
            trial.validate_shared_capacity([], [["a"], ["b"]])
        with self.assertRaises(trial.observation.ObservationIncomplete):
            trial.validate_shared_capacity([{**valid, "shared_admitted": ["a"]}], [["a"], ["b"]])

    def test_sampler_observes_current_registry_not_old_bindings(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = ProjectFixture(Path(directory).resolve())
            fixture.bind()
            fixture.store.reserve_ready(fixture.run.name, 1)
            observed = trial.sample(fixture.home, "outer-session", fixture.project, {}, 1)
            self.assertEqual(observed["shared_workers"], 1)
            self.assertEqual(observed["tasks"][0]["status"], "reserved")
            self.assertNotIn("native_running", observed)
            self.assertNotIn("shared_worktrees", observed)

    def test_claude_stream_keeps_real_owned_process_until_project_quiescence(self):
        # Fake CLI protocol only: a result does not close this input session.
        original = subprocess.Popen
        processes, commands, environments = [], [], []
        terminal_checks = 0
        code = ("import json,sys; frame=json.loads(sys.stdin.readline()); "
                "assert frame['type']=='user' and frame['message']['content']=='fixture'; "
                "print(json.dumps({'type':'result','subtype':'success','is_error':False}),flush=True); "
                "sys.stdin.read()")
        def launch(command, **kwargs):
            commands.append(command)
            environments.append(kwargs['env'])
            process = original([sys.executable, '-c', code], **kwargs)
            processes.append(process)
            return process
        def terminal(_):
            nonlocal terminal_checks
            terminal_checks += 1
            self.assertIsNone(processes[0].poll())
            return terminal_checks >= 2
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with (mock.patch.object(trial.subprocess, 'Popen', side_effect=launch),
                  mock.patch.object(trial.observation, 'discover', return_value={'project': 'fixture'}),
                  mock.patch.object(trial.observation, 'project_terminal', side_effect=terminal),
                  mock.patch.object(trial, 'PROJECT_WAIT_SECONDS', 5)):
                result, _ = trial.invoke_stream(root, root, 'claude', 'fixture', 30)
            self.assertEqual(commands[0][commands[0].index('--input-format') + 1], 'stream-json')
            self.assertEqual(environments[0]['LOCAL_WORKFLOW_STATE_HOME'], str(root / 'agent-workflows'))
            self.assertEqual(terminal_checks, 2)
            self.assertTrue(result['completed'])
            self.assertTrue(result['cleanup_verified'])
            self.assertFalse(result['forced_cleanup'])
            self.assertFalse(result['timed_out'])

    def test_codex_owning_app_stays_open_after_turn_until_project_quiescence(self):
        import hashlib
        import native_app_server
        from types import SimpleNamespace
        checks = []
        class Server:
            def __init__(self, command, project, environment, notify, **kwargs):
                self.process = SimpleNamespace(pid=999999, returncode=None)
                self.stdout_hash = hashlib.sha256()
                self.stderr_hash = hashlib.sha256()
                self.cleanup_verified, self.forced_cleanup = True, False
                self.notify, self.closed = notify, False
            def request(self, method, params, **kwargs):
                if method == 'config/read':
                    return {'config': {}}
                if method == 'thread/start':
                    return {'thread': {'id': 'fixture-native'}}
                if method == 'turn/start':
                    self.notify({'method':'turn/completed', 'params': {
                        'threadId':'fixture-native', 'turn': {'status':'completed'}}})
                return {}
            def send(self, value):
                pass
            def receive(self, timeout):
                pass
            def close(self):
                checks.append('closed')
                self.process.returncode = 0
        def terminal(_):
            self.assertNotIn('closed', checks)
            checks.append('observed')
            return len(checks) == 2
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with (mock.patch.object(native_app_server, 'NativeServer', Server),
                  mock.patch.object(native_app_server, 'child_snapshot', return_value={}),
                  mock.patch.object(trial, 'codex_command', return_value=['fixture']),
                  mock.patch.object(trial, 'validate_codex_permissions'),
                  mock.patch.object(trial, 'sample', return_value=None),
                  mock.patch.object(trial.observation, 'discover', return_value={}),
                  mock.patch.object(trial.observation, 'project_terminal', side_effect=terminal)):
                result, _ = trial.invoke_codex(root, root, 'fixture', 30)
            self.assertEqual(checks, ['observed', 'observed', 'closed'])
            self.assertTrue(result['completed'])
            self.assertTrue(result['cleanup_verified'])

    def test_project_wait_is_bounded_read_only_observation(self):
        with (mock.patch.object(trial.observation, 'discover', return_value={'state': 'active'}),
              mock.patch.object(trial.observation, 'project_terminal', return_value=False),
              mock.patch.object(trial, 'invoke') as invoke):
            with self.assertRaises(trial.observation.ObservationIncomplete):
                trial.wait_project(Path('/fixture'), Path('/project'), time.monotonic() + .01)
            invoke.assert_not_called()


if __name__ == "__main__":
    unittest.main()
