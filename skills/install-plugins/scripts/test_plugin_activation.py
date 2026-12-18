"""Local Codex activation proof with disposable, approved test applications."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import install_plugins as installer
from plugin_activation import reconcile
from plugin_hook_rpc import CodexHookRpc
from plugin_native import InstallError
from test_install_plugins import FakeNative, marketplace, write


EXPECTED = dict(build_identity="a" * 64, catalog_identity="b" * 64)
MATCH = dict(EXPECTED, catalog_observed=True, worker="never print this")
STALE = dict(MATCH, build_identity="c" * 64)
SCHEMA = dict(MATCH, catalog_identity="d" * 64)


class ActivationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.native = FakeNative(self.base)
        self.native.env["CODEX_THREAD_ID"] = "task"
        self.root = marketplace(self.base / "source", "codex")
        self.config = write(self.native.home / "config.toml",
                            '[projects.' + json.dumps(str(self.root)) + ']\ntrust_level="trusted"\n')
        for item in ("one", "two"):
            plugin = self.root / item
            manifest = plugin / ".codex-plugin/plugin.json"
            data = json.loads(manifest.read_text())
            data["mcpServers"] = {item: {"command": "python3"}}
            write(manifest, data)
            declaration = {"schema": 1, "server": item}
            write(plugin / "plugin-state.json", declaration)
            write(plugin / "plugin-runtime.json", dict(declaration, status_skill="chosen"))
            plugin_id = item + "@fixture-market"
            write(self.native.home / "plugins/install-plugins/applications" / (plugin_id + ".json"),
                  dict(declaration, plugin=plugin_id))
            write(plugin / "scripts/plugin_state.py", f"""import json,sys
from pathlib import Path
state = dict(status="current", previous=1, expected=1)
if sys.argv[1] == "runtime":
    assert "cache" in Path(__file__).parts
    state = {EXPECTED!r}
print(json.dumps(state))
""")
        self.connection = self.enterContext(patch("plugin_activation.CodexHookRpc"))
        self.rpc = self.connection.return_value.__enter__.return_value
        self.rpc.request.return_value = {}
        self.enterContext(patch("plugin_activation.time.sleep"))

    def install(self):
        result = installer.run(installer.parser().parse_args(["--local", str(self.root)]), self.native)
        self.assertNotIn("never print this", str(result))
        return result

    def test_one_refresh_for_two_servers_including_unchanged_and_schema_only(self):
        self.rpc.runtime_status.return_value = MATCH
        config = self.config.read_bytes()
        initial = self.install()
        self.rpc.request.assert_not_called()
        self.assertEqual(initial["results"][0]["mcp_activation"]["one"]["status"], "current")
        self.assertNotIn("fresh host", installer.operator_summary(initial))
        self.rpc.runtime_status.side_effect = [STALE, SCHEMA, MATCH, MATCH]
        result = self.install()
        self.rpc.request.assert_called_once_with("config/mcpServer/reload", None)
        self.assertTrue(self.connection.call_args.kwargs["require_daemon"])
        for key, row in zip(("one", "two"), result["results"], strict=True):
            self.assertEqual(row["status"], "unchanged")
            evidence = row["mcp_activation"][key]
            self.assertEqual(evidence["status"], "refreshed")
            self.assertEqual(evidence["observed"], EXPECTED)
            self.assertNotEqual(evidence["before"], EXPECTED)
        self.assertEqual(self.config.read_bytes(), config)
        self.assertNotIn("restart", installer.operator_summary(result).lower())

    def test_stale_restart_only_for_confirmed_drift(self):
        self.rpc.runtime_status.return_value = STALE
        result = self.install()
        self.rpc.request.assert_called_once_with("config/mcpServer/reload", None)
        self.assertLessEqual(self.rpc.runtime_status.call_count, 8)
        self.assertEqual(result["results"][0]["mcp_activation"]["one"]["status"], "restart_required")
        message = installer.operator_summary(result)
        self.assertIn("Exit", message)
        self.assertIn("$one:chosen --status", message)
        self.assertIn("/daemon", message)

    def test_shared_refresh_invalidates_matching_sibling_and_allows_delayed_start(self):
        self.rpc.runtime_status.side_effect = [MATCH, STALE, None, STALE, None, MATCH, None]
        first, second = self.install()["results"]
        self.rpc.request.assert_called_once()
        self.assertEqual(first["mcp_activation"]["one"]["status"], "unverified")
        self.assertNotIn("observed", first["mcp_activation"]["one"])
        self.assertEqual(second["mcp_activation"]["two"]["status"], "refreshed")

    def test_bad_digest_is_not_a_barrier_to_a_valid_sibling(self):
        bad = dict(MATCH, build_identity="never print this")
        self.rpc.runtime_status.side_effect = [bad, STALE, bad, MATCH, bad, bad]
        first, second = self.install()["results"]
        self.rpc.request.assert_called_once()
        self.assertEqual(first["mcp_activation"]["one"]["status"], "unverified")
        self.assertEqual(second["mcp_activation"]["two"]["status"], "refreshed")

    def test_authorization_change_before_refresh_blocks_whole_batch(self):
        def revoke(plugin, server):
            if server == "two":
                (self.native.home / "plugins/install-plugins/applications/one@fixture-market.json").unlink()
            return STALE
        self.rpc.runtime_status.side_effect = revoke
        result = self.install()
        self.rpc.request.assert_not_called()
        self.assertEqual(result["results"][0]["reload"], "deferred")
        self.assertNotIn("Exit", installer.operator_summary(result))

    def test_installation_changed_after_probe_cannot_report_current(self):
        def change(plugin, server):
            if server == "two":
                target = Path(self.native.rows[0]["installPath"])
                write(target / "changed", "different")
            return MATCH

        self.rpc.runtime_status.side_effect = change
        result = self.install()
        self.assertTrue(all(r["reload"] == "deferred" for r in result["results"]))
        self.assertNotIn("catalog verified", installer.operator_summary(result))
        self.rpc.request.assert_not_called()

    def test_database_conflict_defers_refresh(self):
        self.rpc.runtime_status.side_effect = [STALE, dict(MATCH, database_status="incompatible")]
        result = self.install()
        self.rpc.request.assert_not_called()
        self.assertTrue(all(r["reload"] == "deferred" for r in result["results"]))
        self.assertNotIn("/daemon", installer.operator_summary(result))

    def test_conflicting_live_workflow_expectation_blocks_shared_refresh(self):
        self.rpc.runtime_status.side_effect = [
            STALE, dict(MATCH, database_status="current", workflow_version=1, expected_workflow_version=2),
            MATCH, MATCH,
        ]
        result = self.install()
        self.rpc.request.assert_not_called()
        self.assertTrue(all(r["reload"] == "deferred" for r in result["results"]))
        self.assertNotIn("Exit", installer.operator_summary(result))

    def test_conflicting_partial_workflow_evidence_blocks_refresh(self):
        self.rpc.runtime_status.side_effect = [dict(STALE, workflow_version=2), MATCH]
        result = self.install()
        self.rpc.request.assert_not_called()
        self.assertTrue(all(r["reload"] == "deferred" for r in result["results"]))

    def test_probe_rejects_metadata_commands(self):
        write(self.root / "one/plugin-runtime.json", dict(schema=1, server="one", command="never print this"))
        self.rpc.runtime_status.return_value = MATCH
        self.assertNotEqual(self.install()["results"][0]["mcp_activation"]["one"]["status"], "current")
        self.rpc.request.assert_not_called()

    def test_unobserved_and_unsupported_are_not_current(self):
        (self.root / "two/plugin-runtime.json").unlink()
        self.rpc.runtime_status.return_value = dict(MATCH, catalog_observed=False)
        first, second = self.install()["results"]
        self.assertEqual(first["mcp_activation"]["one"]["status"], "unverified")
        self.assertEqual(second["mcp_activation"]["two"]["status"], "unsupported")
        self.rpc.request.assert_not_called()

    def test_unresolved_sibling_suppresses_all_restarts_and_refreshes(self):
        (self.native.home / "plugins/install-plugins/applications/two@fixture-market.json").unlink()
        result = self.install()
        self.connection.assert_not_called()
        self.assertNotIn("/daemon", installer.operator_summary(result))
        self.assertEqual(result["results"][0]["mcp_activation"]["one"]["status"], "blocked")

    def test_no_thread_or_unavailable_daemon_never_spawns_a_replacement(self):
        thread = self.native.env.pop("CODEX_THREAD_ID")
        self.assertEqual(self.install()["results"][0]["mcp_activation"]["one"]["status"], "unverified")
        self.connection.assert_not_called()
        self.native.env["CODEX_THREAD_ID"] = thread
        self.connection.side_effect = InstallError("unknown", "never print this")
        self.assertEqual(self.install()["results"][0]["mcp_activation"]["one"]["status"], "unverified")

    def test_lost_refresh_reply_does_not_retry_the_write(self):
        self.rpc.runtime_status.return_value = STALE
        self.rpc.request.side_effect = TimeoutError("never print this")
        result = self.install()
        self.rpc.request.assert_called_once()
        evidence = result["results"][0]["mcp_activation"]["one"]
        self.assertEqual(evidence["refresh"], "unconfirmed")
        self.assertEqual(evidence["status"], "restart_required")

    def test_lost_reply_rechecks_on_verified_connection_without_claiming_refresh(self):
        followup = Mock()
        self.connection.return_value.__enter__.side_effect = [self.rpc, followup]
        self.rpc.runtime_status.side_effect = [STALE, MATCH]
        self.rpc.request.side_effect = TimeoutError("never print this")
        followup.runtime_status.return_value = MATCH
        result = self.install()
        self.rpc.request.assert_called_once_with("config/mcpServer/reload", None)
        followup.request.assert_not_called()
        self.assertTrue(self.connection.call_args.kwargs["require_daemon"])
        self.assertEqual(followup.runtime_status.call_count, 2)
        for key, row in zip(("one", "two"), result["results"], strict=True):
            evidence = row["mcp_activation"][key]
            self.assertEqual(evidence["refresh"], "unconfirmed")
            self.assertEqual(evidence["status"], "current")
            self.assertEqual(evidence["observed"], EXPECTED)
        self.assertIn("Refresh unconfirmed", installer.operator_summary(result))

    def test_unexpected_reply_and_failed_reconnect_leave_all_observations_unverified(self):
        self.connection.return_value.__enter__.side_effect = [self.rpc, OSError()]
        self.rpc.runtime_status.side_effect = [STALE, MATCH]
        self.rpc.request.return_value = None
        result = self.install()
        self.rpc.request.assert_called_once()
        self.assertEqual(self.connection.call_count, 2)
        for key, row in zip(("one", "two"), result["results"], strict=True):
            evidence = row["mcp_activation"][key]
            self.assertEqual(evidence["status"], "unverified")
            self.assertNotIn("observed", evidence)
        self.assertNotIn("Exit", installer.operator_summary(result))

    def test_runtime_inventory_and_tool_call_share_recheck_deadline(self):
        client = CodexHookRpc(self.native, self.root, require_daemon=True, timeout=5)
        client.runtime = "active_daemon"
        client.deadline = 105
        client.connection = Mock()
        annotations = dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
        row = dict(name="one", pluginId="one@fixture-market", runtimeStatus="connected",
                   tools={"runtime_status": {"annotations": annotations}})
        now = [100]
        deadlines = []

        def receive(deadline):
            deadlines.append(deadline)
            now[0] = 104
            result = {"data": [row]} if len(deadlines) == 1 else {"structuredContent": MATCH}
            return json.dumps({"id": len(deadlines), "result": result})

        client.connection.receive.side_effect = receive
        with patch("plugin_hook_rpc.time.monotonic", side_effect=lambda: now[0]):
            self.assertEqual(client.runtime_status(row["pluginId"], row["name"]), MATCH)
            self.assertEqual(deadlines, [105, 105])
            now[0] = 105
            with self.assertRaises(InstallError):
                client.runtime_status(row["pluginId"], row["name"])
            self.assertEqual(client.connection.send.call_count, 2)

    def test_recheck_does_not_sleep_past_budget_or_restart_timer_for_sibling(self):
        items = [{"installed": EXPECTED} for _ in range(2)]
        targets = [({"plugin": "fixture", "application_state": {}}, str(i), item)
                   for i, item in enumerate(items)]
        now = [100]

        def status(plugin, server):
            if self.rpc.runtime_status.call_count == 3:
                now[0] += 4.9
            return STALE

        self.rpc.runtime_status.side_effect = status
        with patch("plugin_activation.time.monotonic", side_effect=lambda: now[0]), \
                patch("plugin_activation.time.sleep") as sleep:
            reconcile(self.native, self.root, targets, False, lambda: True)
            self.assertEqual(self.rpc.deadline, 105)
            self.assertEqual(self.rpc.runtime_status.call_count, 4)
            sleep.assert_not_called()

    def test_unconfirmed_refresh_cannot_reconnect_after_approval_revoked(self):
        self.rpc.runtime_status.return_value = STALE

        def revoke(*args):
            (self.native.home / "plugins/install-plugins/applications/one@fixture-market.json").unlink()
            raise TimeoutError

        self.rpc.request.side_effect = revoke
        result = self.install()
        self.connection.assert_called_once()
        self.assertTrue(all(r["reload"] == "deferred" for r in result["results"]))
        self.assertNotIn("Exit", installer.operator_summary(result))

    def test_invalid_owner_or_tool_never_called(self):
        client = CodexHookRpc(self.native, self.root, require_daemon=True)
        client.runtime = "active_daemon"
        annotations = dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
        row = dict(name="one", pluginId="one@fixture-market", runtimeStatus="connected",
                   tools={"runtime_status": {"annotations": annotations}})
        for changes in ({"pluginId": "other"}, {"runtimeStatus": "notStarted"}, {"tools": {}},
                        {"httpOrigin": "https://example.com"}, {"environmentId": 12}):
            with patch.object(client, "_exchange", return_value={"data": [dict(row, **changes)]}) as rpc:
                self.assertIsNone(client.runtime_status(row["pluginId"], row["name"]))
                rpc.assert_called_once()
        with patch.object(client, "_exchange", side_effect=[
            {"data": [dict(row, environmentId="local")]},
            {"isError": False, "content": [{"type": "text", "text": json.dumps(MATCH)}]},
        ]) as rpc:
            self.assertEqual(client.runtime_status(row["pluginId"], row["name"]), MATCH)
            rpc.assert_called_with("mcpServer/tool/call", {"threadId": "task", "server": "one",
                                   "tool": "runtime_status", "arguments": {}, "environmentId": "local"})


if __name__ == "__main__":
    unittest.main()
