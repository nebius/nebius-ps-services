"""Selected-hook consent and failure isolation, without a real user home."""
from __future__ import annotations

from contextlib import redirect_stdout
import copy
import io
import os
from pathlib import Path
import sys
import subprocess
import time
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import install_plugins as installer
from plugin_hooks import hook_report
from plugin_native import InstallError, Native
from plugin_hook_rpc import CodexHookRpc
from plugin_payload import snapshot
from test_install_plugins import FakeNative, marketplace, write


class RpcFixture:
    def __init__(self, native, root):
        self.native, self.root = native, root
        self.runtime = "active_daemon"
        self.calls, self.writes = [], []
        self.features, self.policy = {}, None
        self.saved = {}
        self.loaded = None
        self.error, self.mutate, self.changed_inventory = None, None, False
        self.hooks = [{"key": 'selected."odd.key"', "source": "plugin", "pluginId": "one@fixture-market",
                       "sourcePath": str(root / "hooks/hooks.json"), "isManaged": False,
                       "currentHash": "native-hash/content-hash", "enabled": False, "trustStatus": "untrusted"},
                      {"key": "unrelated", "pluginId": None, "source": "user", "enabled": False}]

    def __call__(self, *_):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def request(self, method, params):
        self.calls.append((method, copy.deepcopy(params)))
        if method == "config/read":
            return {"config": {"features": self.features}, "layers": [
                {"name": {"type": "user", "file": str(self.native.home / "config.toml"), "profile": None},
                 "config": {"hooks": {"state": self.saved}}, "version": "native-version"}]}
        if method == "skills/list":
            return {"data": [{"cwd": params["cwds"][0], "skills": [], "errors": []}]}
        if method == "configRequirements/read":
            return {"requirements": self.policy}
        if method == "hooks/list":
            if "threadId" in params:
                return {"data": [{"hooks": self.loaded, "warnings": [], "errors": []}]}
            if self.changed_inventory and sum(name == method for name, _ in self.calls) > 1:
                self.hooks[0]["currentHash"] = "different-native-hash"
            return {"data": [{"hooks": copy.deepcopy(self.hooks), "warnings": [], "errors": []}]}
        if method == "config/batchWrite":
            self.writes.append(copy.deepcopy(params))
            if self.error:
                raise InstallError(self.error, "Fixture native rejection")
            for item in self.hooks:
                if item.get("pluginId") == "one@fixture-market":
                    item.update(enabled=True, trustStatus="trusted")
                    declaration, _, content = item["currentHash"].partition("/")
                    self.saved[item["key"]] = dict(enabled=True, trusted_hash=declaration, trusted_content_hash=content)
            if self.mutate:
                self.mutate()
            return {"status": "ok", "filePath": str(self.native.home / "config.toml")}
        raise AssertionError(method)


class HookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="plugin-hook-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = marketplace(self.base / "repo", "codex", names=("one",)) / "one"
        write(self.root / "hooks/hooks.json", {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "true"}]}]}})
        self.native = Native("codex", env={"HOME": str(self.base / "home"), "CODEX_HOME": str(self.base / "home/.codex")})
        self.native.home.mkdir(parents=True)
        self.rpc = RpcFixture(self.native, self.root)
        self.digest = snapshot(self.root, "codex", local=True).payload_digest

    def run_hooks(self, **kwargs):
        return hook_report(self.native, "one@fixture-market", self.root, 1,
                           expected_digest=self.digest, rpc_factory=self.rpc, **kwargs)

    def test_selected_only_native_keys_and_version(self):
        unrelated = copy.deepcopy(self.rpc.hooks[1])
        result = self.run_hooks(enable=True)
        self.assertEqual(result["hook_completion"], "complete")
        self.assertEqual(self.rpc.hooks[1], unrelated)
        change = self.rpc.writes[0]
        self.assertEqual(change["expectedVersion"], "native-version")
        self.assertEqual(change["edits"], [{"keyPath": "hooks.state", "value": {
            'selected."odd.key"': {"enabled": True, "trusted_hash": "native-hash/content-hash"}}, "mergeStrategy": "upsert"}])

    def test_read_only_does_not_write_and_repeat_opt_in_refreshes_runtime(self):
        self.assertEqual(self.run_hooks()["hook_trust"], "review_required")
        self.assertFalse(self.rpc.writes)
        self.assertNotIn("skills/list", [method for method, _ in self.rpc.calls])
        self.run_hooks(enable=True)
        self.rpc.writes.clear()
        self.assertEqual(self.run_hooks(enable=True)["hook_completion"], "complete")
        self.assertEqual(len(self.rpc.writes), 1)
        self.assertTrue(self.rpc.writes[0]["reloadUserConfig"])

    def test_refreshes_cached_plugin_before_reading_approval(self):
        self.assertEqual(self.run_hooks(enable=True)["hook_completion"], "complete")
        methods = [m for m, _ in self.rpc.calls]
        self.assertIn("skills/list", methods)
        self.assertLess(methods.index("skills/list"), methods.index("hooks/list"))
        self.assertEqual(self.rpc.calls[methods.index("skills/list")][1],
                         {"cwds": [str(Path.cwd().resolve())], "forceReload": True})

    def test_decl_only_inventory_cannot_authorize_plugin(self):
        self.rpc.hooks[0]["currentHash"] = "only-declaration"
        self.assertEqual(self.run_hooks(enable=True)["hook_completion"], "incomplete")
        self.assertFalse(self.rpc.writes)

    def test_trusted_listing_cannot_hide_missing_persisted_approval(self):
        self.rpc.mutate = self.rpc.saved.clear
        self.assertEqual(self.run_hooks(enable=True)["hook_completion"], "incomplete")
        self.assertEqual(len(self.rpc.writes), 1)

    def test_loaded_thread_is_checked_separately_after_reload(self):
        self.native.env["CODEX_THREAD_ID"] = "fixture"
        self.rpc.loaded = [dict(self.rpc.hooks[0], currentHash="old", enabled=True, trustStatus="trusted")]
        result = self.run_hooks(enable=True)
        self.assertEqual(result["hook_completion"], "incomplete")
        self.assertEqual(result["hook_trust"], "trusted")
        self.assertEqual(result["hook_runtime_reload"], "requested")
        self.rpc.loaded[0]["currentHash"] = "native-hash"
        self.assertEqual(self.run_hooks(enable=True)["hook_completion"], "complete")

    def test_change_during_final_thread_read_invalidates_result(self):
        self.native.env["CODEX_THREAD_ID"] = "fixture"
        self.rpc.loaded = [dict(self.rpc.hooks[0], currentHash="native-hash", enabled=True, trustStatus="trusted")]
        request = self.rpc.request

        def change(method, params):
            if method == "hooks/list" and "threadId" in params:
                write(self.root / "changed", "drift")
            return request(method, params)

        with patch.object(self.rpc, "request", side_effect=change):
            self.assertEqual(self.run_hooks(enable=True).get("hook_code"), "HOOK_SOURCE_CHANGED")

    def test_bad_refresh_response_stops_before_approval(self):
        request = self.rpc.request

        def malformed(method, params):
            return {"data": []} if method == "skills/list" else request(method, params)

        with patch.object(self.rpc, "request", side_effect=malformed):
            self.assertEqual(self.run_hooks(enable=True)["hook_code"], "HOOK_INVENTORY")
        self.assertFalse(self.rpc.writes)

    def test_runtime_refresh_distinguishes_separate_server(self):
        self.rpc.runtime = "fresh_server"
        self.assertEqual(self.run_hooks(enable=True)["hook_runtime_reload"], "new_session_required")
        self.rpc.runtime = "active_daemon"
        self.assertEqual(self.run_hooks(enable=True)["hook_runtime_reload"], "requested")

    def test_global_and_managed_policy_blocks(self):
        for features, policy in [({"hooks": False}, None), ({}, {"allowManagedHooksOnly": True}),
                                 ({}, {"featureRequirements": {"hooks": False}})]:
            with self.subTest(features=features, policy=policy):
                self.rpc.features, self.rpc.policy = features, policy
                self.assertEqual(self.run_hooks(enable=True)["hook_code"], "HOOK_POLICY_BLOCKED")
                self.assertFalse(self.rpc.writes)

    def test_nullable_features_and_requirements(self):
        self.rpc.features = None
        self.rpc.policy = {"featureRequirements": None}
        self.assertEqual(self.run_hooks(enable=True)["hook_completion"], "complete")

    def test_malformed_policy_never_grants_trust(self):
        cases = [([], None), ({}, []), ({}, False), ({}, {"featureRequirements": []}),
                 ({"hooks": 0}, None), ({}, {"allowManagedHooksOnly": "true"}),
                 ({}, {"featureRequirements": {"hooks": 0}})]
        for features, policy in cases:
            with self.subTest(features=features, policy=policy):
                self.rpc.features, self.rpc.policy = features, policy
                self.assertEqual(self.run_hooks(enable=True)["hook_completion"], "incomplete")
                self.assertFalse(self.rpc.writes)

    def test_inventory_identity_refusals(self):
        original = copy.deepcopy(self.rpc.hooks)
        mutations = [lambda h: h.append(dict(h[0])), lambda h: h.clear(),
                     lambda h: h[0].update(sourcePath="/outside/hooks.json"),
                     lambda h: h[0].update(pluginId="other@fixture-market"),
                     lambda h: h[0].update(isManaged=True),
                     lambda h: h[0].update(currentHash=None)]
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.rpc.hooks = copy.deepcopy(original)
                mutate(self.rpc.hooks)
                self.assertEqual(self.run_hooks(enable=True)["hook_completion"], "incomplete")
                self.assertFalse(self.rpc.writes)

    def test_preinstallation_digest_drift_rejected_before_rpc(self):
        write(self.root / "changed.py", "print('changed')")
        self.assertEqual(self.run_hooks(enable=True)["hook_code"], "HOOK_SOURCE_CHANGED")
        self.assertFalse(self.rpc.calls)

    def test_native_hash_drift_rejected_before_write(self):
        self.rpc.changed_inventory = True
        self.assertEqual(self.run_hooks(enable=True)["hook_code"], "HOOK_SOURCE_CHANGED")
        self.assertFalse(self.rpc.writes)

    def test_change_during_write_remains_incomplete(self):
        self.rpc.mutate = lambda: write(self.root / "changed.py", "print('changed')")
        self.assertEqual(self.run_hooks(enable=True)["hook_code"], "HOOK_SOURCE_CHANGED")
        self.assertEqual(len(self.rpc.writes), 1)

    def test_native_rejection_and_timeout_do_not_retry(self):
        for code in ["HOOK_NATIVE_REJECTED", "HOOK_TIMEOUT"]:
            with self.subTest(code=code):
                self.rpc.error = code
                self.rpc.writes.clear()
                result = self.run_hooks(enable=True)
                self.assertEqual(result["hook_code"], code)
                self.assertEqual(result["hook_effects"], "reconciliation_required")
                self.assertEqual(len(self.rpc.writes), 1)

    def test_claude_reports_enablement_without_claiming_trust(self):
        native = FakeNative(self.base, "claude")
        root = marketplace(self.base / "claude-repo", "claude", names=("one",)) / "one"
        native.rows = [{"id": "one@fixture-market", "scope": "user", "enabled": False}]
        result = hook_report(native, "one@fixture-market", root, 1, enable=True,
                             expected_digest=snapshot(root, "claude", local=True).payload_digest)
        self.assertIn(("enable", "one@fixture-market", "--scope", "user"), native.effects)
        self.assertEqual(result["hook_trust"], "not_applicable")
        self.assertEqual(result["hook_completion"], "incomplete")

    def test_no_hook_package_requires_no_native_trust(self):
        result = hook_report(self.native, "one@fixture-market", self.root, 0, enable=True, rpc_factory=self.rpc)
        self.assertEqual(result["hook_completion"], "not_required")
        self.assertFalse(self.rpc.calls)


class RpcTransportTests(unittest.TestCase):
    def test_broken_pipe_close_still_reaps_process(self):
        rpc = CodexHookRpc(SimpleNamespace(env={}), Path.cwd())
        rpc.process = SimpleNamespace(stdin=Mock(), stdout=Mock(), wait=Mock())
        rpc.process.stdin.close.side_effect = BrokenPipeError()
        rpc.__exit__(None, None, None)
        rpc.process.wait.assert_called_once()
        rpc.process.stdout.close.assert_called_once()

    def test_backpressure_is_inside_request_deadline(self):
        code = "import sys,json,time; r=json.loads(sys.stdin.readline()); print(json.dumps({'id':r['id'],'result':{}}),flush=True); time.sleep(2)"
        def launch(_command, **kwargs):
            return subprocess.Popen([sys.executable, "-u", "-c", code], **kwargs)
        native = SimpleNamespace(env={"PATH": os.environ["PATH"]})
        with CodexHookRpc(native, Path.cwd(), timeout=0.15, popen=launch,
                          runner=Mock(return_value=SimpleNamespace(returncode=1))) as rpc:
            started = time.monotonic()
            with self.assertRaises(InstallError) as error:
                rpc.request("config/batchWrite", {"padding": "x" * 500000})
            self.assertEqual(error.exception.code, "HOOK_TIMEOUT")
            self.assertLess(time.monotonic() - started, 1)
        self.assertIsNotNone(rpc.process.returncode)

    def test_native_errors_and_notifications_are_bounded(self):
        code = """import sys,json
for line in sys.stdin:
 r=json.loads(line)
 if 'id' not in r: continue
 if r['method']=='initialize':
  print(json.dumps({'id':r['id'],'result':{}}),flush=True)
 else:
  print(json.dumps({'method':'notification'}),flush=True)
  print(json.dumps({'id':r['id'],'error':{'message':'private-native-detail'}}),flush=True)
"""
        def launch(_command, **kwargs):
            return subprocess.Popen([sys.executable, "-u", "-c", code], **kwargs)
        native = SimpleNamespace(env={"PATH": os.environ["PATH"]})
        with CodexHookRpc(native, Path.cwd(), popen=launch,
                          runner=Mock(return_value=SimpleNamespace(returncode=1))) as rpc:
            with self.assertRaises(InstallError) as error:
                rpc.request("hooks/list", {})
            self.assertEqual(error.exception.code, "HOOK_NATIVE_REJECTED")
            self.assertNotIn("private-native-detail", str(error.exception))
        self.assertIsNotNone(rpc.process.returncode)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="plugin-hook-integration-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = marketplace(self.base / "repo", "codex", names=("one",))
        self.native = FakeNative(self.base)

    def args(self, *extra):
        return installer.parser().parse_args(["--local", str(self.root), "--agent", "codex", *extra])

    def test_install_unchanged_update_and_omission(self):
        installer.run(self.args(), self.native)
        self.assertNotIn(("hooks", "one@fixture-market"), self.native.effects)
        result = installer.run(self.args("--trust-and-enable-hooks"), self.native)
        self.assertEqual(result["results"][0]["status"], "unchanged")
        self.assertIn(("hooks", "one@fixture-market"), self.native.effects)
        self.native.effects.clear()
        args = installer.parser().parse_args(["--update", "one@fixture-market", "--trust-and-enable-hooks"])
        result = installer.run(args, self.native)
        self.assertEqual(result["results"][0]["hook_completion"], "complete")
        self.assertIn(("hooks", "one@fixture-market"), self.native.effects)

    def test_new_install_calls_hooks_after_receipt(self):
        original = self.native.hooks
        def verify(*args, **kwargs):
            self.assertTrue((self.native.home / "plugins/install-plugins/receipts/one@fixture-market.json").exists())
            return original(*args, **kwargs)
        with patch.object(self.native, "hooks", side_effect=verify):
            self.assertEqual(installer.run(self.args("--trust-and-enable-hooks"), self.native)["results"][0]["hook_completion"], "complete")

    def test_complete_approval_before_next_install_can_interrupt(self):
        self.root = marketplace(self.base / "multi", "codex")
        original = self.native.install

        def second_interrupt(plugin_id, **kwargs):
            if plugin_id.startswith("two@"):
                raise KeyboardInterrupt
            return original(plugin_id, **kwargs)

        with patch.object(self.native, "install", side_effect=second_interrupt), self.assertRaises(KeyboardInterrupt):
            installer.run(self.args("--trust-and-enable-hooks"), self.native)
        self.assertIn(("hooks", "one@fixture-market"), self.native.effects)
        self.assertNotIn(("remove", "one@fixture-market"), self.native.effects)

    def test_invalid_combinations_have_no_effects(self):
        for action in [["--check"], ["--remove", "one@fixture-market"]]:
            args = installer.parser().parse_args([*action, "--trust-and-enable-hooks"])
            with self.assertRaisesRegex(InstallError, "applies only"):
                installer.run(args, self.native)
        self.assertFalse(self.native.effects)

    def test_incomplete_trust_preserves_install_and_fails_cli(self):
        incomplete = {"hook_completion": "incomplete", "hook_code": "FIXTURE_BLOCK"}
        with patch.object(self.native, "hooks", return_value=incomplete):
            result = installer.run(self.args("--trust-and-enable-hooks"), self.native)
        self.assertEqual(result["results"][0]["status"], "installed")
        self.assertEqual(len(self.native.rows), 1)
        self.assertFalse(any(effect[0] == "remove" for effect in self.native.effects))
        with patch.object(installer, "run", return_value=result), patch.dict(os.environ, {"INSTALL_PLUGINS_SNAPSHOT": str(Path(installer.__file__).parent.resolve())}), redirect_stdout(io.StringIO()):
            self.assertEqual(installer.main(["--local", str(self.root), "--trust-and-enable-hooks"]), 1)

    def test_continuation_binds_source_home_and_selection(self):
        args = self.args("--trust-and-enable-hooks")
        basis = installer.continuation_basis(args, self.native, self.root)
        self.native.env["INSTALL_PLUGINS_HOOK_SOURCE_DIGEST"] = basis
        write(self.root / "one/changed.py", "changed")
        with self.assertRaisesRegex(InstallError, "Continuation source or scope changed"):
            installer.run(args, self.native)
        self.assertFalse(self.native.effects)

    def test_help_remains_effect_free(self):
        with patch.object(installer, "run") as run, redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                installer.main(["--help", "--trust-and-enable-hooks"])
        self.assertEqual(raised.exception.code, 0)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
