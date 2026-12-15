"""Busy application upgrades in an isolated Codex home."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install_plugins as installer
import plugin_state
from plugin_hook_rpc import CodexHookRpc
from plugin_native import InstallError
from test_install_plugins import FakeNative, marketplace, write

PLUGIN = "one@fixture-market"


class Daemon:
    def __init__(self, native):
        self.native = native
        self.server = {"enabled_tools": ["one"]}
        self.writes = []
        self.reloads = 0
        self.version = 1
        self.reject = None
        self.on_refresh = lambda: None
        self.runtime = "active_daemon"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def request(self, method, params):
        path = str(self.native.home / "config.toml")
        if method == "config/read":
            cfg = {"plugins": {PLUGIN: {"enabled": True, "mcp_servers": {"fixture": self.server.copy()}}}}
            return {"config": cfg, "layers": [{"name": {"type": "user", "file": path},
                    "version": str(self.version), "config": cfg}]}
        if method == "config/batchWrite":
            assert params["reloadUserConfig"] is True
            assert params["expectedVersion"] == str(self.version) and params["filePath"] == path
            edit, = params["edits"]
            assert edit["keyPath"] == "plugins.one@fixture-market.mcp_servers.fixture.enabled"
            self.writes.append(edit["value"])
            if self.reject == len(self.writes):
                raise InstallError("HOOK_NATIVE_REJECTED", "fixture")
            self.version += 1
            if edit["value"] is None:
                self.server.pop("enabled", None)
            else:
                self.server["enabled"] = edit["value"]
            return {"status": "ok", "filePath": path, "version": str(self.version)}
        if method == "config/mcpServer/reload":
            self.reloads += 1
            self.on_refresh()
            return {}
        raise AssertionError(method)


class PauseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.native = FakeNative(base)
        self.root = marketplace(base / "repo", "codex", names=("one",))
        self.local = ["--local", str(self.root), "--agent", "codex"]
        self.run_install(*self.local)
        self.native.effects.clear()
        self.policy = self.native.home / "plugins/install-plugins/applications" / (PLUGIN + ".json")
        declaration = {"schema": 1, "server": "fixture"}
        write(self.policy, dict(declaration, plugin=PLUGIN))
        write(self.root / "one/plugin-state.json", declaration)
        write(self.native.home / "config.toml", f'[projects."{self.root}"]\ntrust_level="trusted"\n')
        self.daemon = Daemon(self.native)
        self.busy = True
        self.calls = []
        self.apply_error = False
        self.daemon.on_refresh = lambda: setattr(self, "busy", self.daemon.server.get("enabled") is not False)
        self.rpc = self.enterContext(patch("plugin_hook_rpc.CodexHookRpc", return_value=self.daemon))
        self.enterContext(patch.object(plugin_state, "invoke", self.invoke))
        self.enterContext(patch("time.sleep"))

    def invoke(self, native, root, phase, before=None):
        self.calls.append(phase)
        if self.busy or (self.apply_error and phase == "apply"):
            raise plugin_state.refused("APPLICATION_BUSY")
        return {"status": "required" if phase == "preflight" else "upgraded", "previous": 1, "expected": 2}

    def run_install(self, *args):
        return installer.run(installer.parser().parse_args(args), self.native)["results"][0]

    def pause(self):
        return self.run_install(*self.local, "--pause-mcp")

    def test_busy_local_retries_preflight_and_restores_absent_setting(self):
        row = self.pause()
        self.assertEqual(row["application_state"]["status"], "upgraded")
        self.assertEqual(self.calls, ["preflight", "preflight", "apply"])
        self.assertEqual(row["mcp_pause"]["status"], "restored")
        self.assertEqual(self.daemon.writes, [False, None])
        self.assertEqual(self.daemon.server, {"enabled_tools": ["one"]})
        self.assertEqual(self.daemon.reloads, 2)
        self.assertEqual(row["activation"], "not_observed")

    def test_no_opt_in_or_no_busy_never_connects(self):
        self.assertEqual(self.run_install(*self.local)["code"], "APPLICATION_BUSY")
        self.busy = False
        self.assertNotIn("mcp_pause", self.pause())
        self.policy.unlink()
        self.assertEqual(self.pause()["application_state"]["status"], "not_authorized")
        self.rpc.assert_not_called()

    def test_registered_update_preserves_explicit_true(self):
        self.daemon.server["enabled"] = True
        row = self.run_install("--update", PLUGIN, "--agent", "codex", "--pause-mcp")
        self.assertEqual(row["status"], "updated")
        self.assertEqual(self.daemon.writes, [False, True])

    def test_persistent_busy_restores_and_skips_delivery(self):
        self.daemon.on_refresh = lambda: None
        row = self.pause()
        self.assertEqual(row["code"], "APPLICATION_BUSY")
        self.assertEqual(row["mcp_pause"]["status"], "restored")
        self.assertLessEqual(len(self.calls), 5)
        self.assertNotIn(("install", PLUGIN), self.native.effects)

    def test_unsupported_modes(self):
        for argv in (["--check"], ["--remove", PLUGIN], ["--remote", "owner/repo", "--all"],
                     [*self.local, "--force"], ["--local", str(self.root), "--agent", "claude"]):
            with self.subTest(argv=argv), self.assertRaises(InstallError):
                self.run_install(*argv, "--pause-mcp")
        self.assertFalse(self.native.effects)

    def test_incomplete_upgrade_stays_paused_until_compatible_retry(self):
        self.apply_error = True
        row = self.pause()
        self.assertEqual(row["application_state"]["status"], "incomplete")
        self.assertEqual(row["mcp_pause"]["status"], "recovery_required")
        self.assertEqual(self.daemon.writes, [False])
        self.apply_error = False
        retry = self.pause()
        self.assertEqual(retry["status"], "unchanged")
        self.assertEqual(retry["mcp_pause"]["status"], "restored")
        self.assertEqual(self.daemon.writes, [False, None])

    def test_user_disabled_override_is_never_reenabled(self):
        self.daemon.server["enabled"] = False
        self.assertEqual(self.pause()["code"], "MCP_PAUSE_UNVERIFIED")
        self.assertEqual(self.daemon.writes, [])
        self.assertEqual(self.daemon.reloads, 0)

    def test_first_install_no_running_owner_and_unsupported_identifiers(self):
        self.native.rows.clear()
        self.assertEqual(self.pause()["code"], "APPLICATION_BUSY")
        self.rpc.assert_not_called()
        from plugin_pause import Pause
        with self.assertRaises(InstallError):
            Pause(self.native, self.root, PLUGIN, "other.key", self.policy)

    def test_fresh_server_cannot_substitute_for_daemon(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        popen = Mock()
        with self.assertRaises(InstallError):
            with CodexHookRpc(self.native, self.root, require_daemon=True, popen=popen,
                              runner=lambda *a, **k: SimpleNamespace(returncode=1)):
                self.fail("No daemon is available")
        popen.assert_not_called()

    def test_rejected_pause_does_not_undo_concurrent_disable(self):
        request = self.daemon.request

        def competing_write(method, params):
            if method == "config/batchWrite":
                self.daemon.server["enabled"] = False
                self.daemon.version += 1
                raise InstallError("HOOK_NATIVE_REJECTED", "conflict")
            return request(method, params)
        self.daemon.request = competing_write
        row = self.pause()
        self.assertEqual(row["mcp_pause"]["status"], "recovery_required")
        self.assertIs(self.daemon.server["enabled"], False)
        self.assertNotIn(("install", PLUGIN), self.native.effects)
        self.daemon.request = request
        self.assertEqual(self.pause()["code"], "MCP_PAUSE_UNVERIFIED")
        self.assertFalse(self.daemon.writes)

    def test_restore_failure_survives_reinstall_and_is_reported(self):
        self.daemon.reject = 2
        row = self.pause()
        self.assertEqual(row["status"], "installed")
        self.assertEqual(row["mcp_pause"]["status"], "recovery_required")
        self.assertEqual(self.run_install(*self.local)["code"], "MCP_PAUSE_PENDING")
        self.assertEqual(self.pause()["mcp_pause"]["status"], "restored")
        self.assertNotIn("enabled", self.daemon.server)

    def test_refresh_refusal_before_replacement_restores_prior(self):
        def refused_refresh():
            if self.daemon.reloads == 1:
                raise InstallError("HOOK_NATIVE_REJECTED", "fixture")
        self.daemon.on_refresh = refused_refresh
        row = self.pause()
        self.assertEqual(row["code"], "MCP_PAUSE_UNVERIFIED")
        self.assertEqual(row["mcp_pause"]["status"], "restored")
        self.assertEqual(self.daemon.writes, [False, None])
        self.assertNotIn(("install", PLUGIN), self.native.effects)

    def test_trust_revoked_during_refresh_fences_replacement(self):
        self.daemon.on_refresh = lambda: self.policy.unlink(missing_ok=True)
        row = self.pause()
        self.assertEqual(row["code"], "APPLICATION_TRUST")
        self.assertEqual(self.daemon.writes, [False, None])
        self.assertNotIn(("install", PLUGIN), self.native.effects)

    def test_changed_server_setting_is_never_overwritten_on_restore(self):
        invoke = self.invoke

        def change(*args):
            result = invoke(*args)
            if args[2] == "apply":
                self.daemon.server["enabled"] = True
            return result
        with patch.object(plugin_state, "invoke", change):
            row = self.pause()
        self.assertEqual(row["mcp_pause"]["status"], "recovery_required")
        self.assertIs(self.daemon.server["enabled"], True)
        self.assertEqual(self.daemon.writes, [False])

    def test_update_failure_retains_recovery_in_structured_error(self):
        self.native.fail = PLUGIN
        with self.assertRaises(InstallError) as error:
            self.run_install("--update", PLUGIN, "--agent", "codex", "--pause-mcp")
        self.assertEqual(error.exception.details["mcp_pause"]["status"], "recovery_required")
        self.assertEqual(self.daemon.writes, [False])

    def test_receipt_write_error_preserves_pending_update_recovery(self):
        with patch.object(installer, "atomic", side_effect=OSError("private fixture")), self.assertRaises(InstallError) as error:
            self.run_install("--update", PLUGIN, "--agent", "codex", "--pause-mcp")
        self.assertEqual(error.exception.details["mcp_pause"]["status"], "recovery_required")
        self.assertNotIn("private fixture", str(error.exception))
        self.assertEqual(self.daemon.writes, [False])

    def test_loaded_turn_can_finish_before_retry(self):
        self.native.env["CODEX_THREAD_ID"] = "caller"
        self.daemon.on_refresh = lambda: None
        row = self.pause()
        self.assertEqual(row["code"], "APPLICATION_BUSY")
        self.assertEqual(row["mcp_pause"]["status"], "waiting_for_idle")
        self.assertNotIn(("install", PLUGIN), self.native.effects)
        self.assertEqual(self.daemon.writes, [False])
        self.busy = False
        retry = self.pause()
        self.assertEqual(retry["application_state"]["status"], "upgraded")
        self.assertEqual(retry["mcp_pause"]["status"], "restored")
        self.assertEqual(self.daemon.writes, [False, None])

    def test_second_busy_preflight_ends_deferred_pause(self):
        self.native.env["CODEX_THREAD_ID"] = "caller"
        self.daemon.on_refresh = lambda: None
        self.assertEqual(self.pause()["mcp_pause"]["status"], "waiting_for_idle")
        again = self.pause()
        self.assertEqual(again["code"], "APPLICATION_BUSY")
        self.assertEqual(again["mcp_pause"]["status"], "restored")
        self.assertEqual(self.daemon.writes, [False, None])
        self.assertNotIn(("install", PLUGIN), self.native.effects)

    def test_delivery_after_wait_can_require_recovery(self):
        self.native.env["CODEX_THREAD_ID"] = "caller"
        self.daemon.on_refresh = lambda: None
        self.assertEqual(self.pause()["mcp_pause"]["status"], "waiting_for_idle")
        self.busy, self.apply_error = False, True
        self.assertEqual(self.pause()["mcp_pause"]["status"], "recovery_required")
        self.assertEqual(self.daemon.writes, [False])

    def test_pending_pause_blocks_shutdown_and_selected_removal(self):
        self.apply_error = True
        self.assertEqual(self.pause()["mcp_pause"]["status"], "recovery_required")
        self.native.effects.clear()
        for options in ([*self.local, "--force"], ["--remove", PLUGIN]):
            with self.subTest(options=options), patch.object(installer, "force_shutdown") as stop:
                with self.assertRaises(InstallError) as error:
                    self.run_install(*options)
                self.assertEqual(error.exception.code, "MCP_PAUSE_PENDING")
                stop.assert_not_called()
                self.assertEqual(self.native.effects, [])
        self.assertEqual(self.run_install("--check", PLUGIN)["status"], "installed")
        self.apply_error = False
        self.assertEqual(self.pause()["mcp_pause"]["status"], "restored")

    def test_no_recovery_from_wrong_source(self):
        self.apply_error = True
        self.pause()
        pending = self.policy.parent.parent / "pauses" / (PLUGIN + ".json")
        record = json.loads(pending.read_bytes())
        self.assertEqual(set(record), {"plugin", "server", "source", "prior", "created", "phase"})
        write(pending, dict(record, source="different"))
        self.assertEqual(self.pause()["code"], "MCP_PAUSE_UNVERIFIED")
        self.assertEqual(self.daemon.writes, [False])


if __name__ == "__main__":
    unittest.main()
