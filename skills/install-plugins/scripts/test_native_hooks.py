"""Opt-in hook delivery proof against a credential-free, disposable Codex home."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest

from plugin_hook_socket import HookSocket
from test_install_plugins import marketplace, write
from test_native_pause import request


@unittest.skipUnless(os.getenv("TEST_CODEX_PLUGIN_HOOKS") == "1", "Requires a local Codex installation")
class NativeHookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="hooks-", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = root / "home"
        self.home.mkdir(mode=0o700)
        # Keep background catalog clones out of the disposable local marketplace.
        self.env = {"HOME": str(root), "CODEX_HOME": str(self.home), "PATH": os.environ["PATH"],
                    "GIT_ALLOW_PROTOCOL": "file",
                    "TMPDIR": str(root), "LANG": "en_US.UTF-8"}
        self.repo = marketplace(root / "repo", "codex", names=("one",))
        # The hook ends successful turns before sampling. Even the rejected
        # control has only a loopback discard endpoint, never a real provider.
        write(self.home / "config.toml", f"""model_provider="fixture"
model="gpt-5"
[model_providers.fixture]
name="Fixture"
base_url="http://127.0.0.1:1/v1"
request_max_retries=0
stream_max_retries=0
[projects."{self.repo}"]
trust_level="trusted"
""")
        self.trace = root / "events"
        handler = write(root / "observe.py", f"""import json, sys
from pathlib import Path
event = json.load(sys.stdin)
with Path({str(self.trace)!r}).open("a") as stream:
    print(event["session_id"], sys.argv[1], file=stream)
print(json.dumps({{"continue": False, "stopReason": "fixture"}}))
""")
        self.command = shlex.join([sys.executable, "-B", str(handler)])
        self.manifest = self.repo / "one/.codex-plugin/plugin.json"
        self.declare("first")

    def declare(self, revision):
        data = json.loads(self.manifest.read_bytes())
        data.pop("mcpServers", None)
        command = {"type": "command", "command": self.command + " " + revision}
        data["hooks"] = {"hooks": {"UserPromptSubmit": [{"hooks": [command]}]}}
        write(self.manifest, data)

    def install(self, *, approve=True, update=False):
        installer = Path(__file__).resolve().with_name("install_plugins.py")
        args = ["--update", "one@fixture-market"] if update else ["--local", str(self.repo)]
        if approve:
            args.append("--trust-and-enable-hooks")
        p = subprocess.run([sys.executable, "-B", str(installer), "--agent", "codex", *args],
                           env=self.env, cwd=self.repo, capture_output=True, timeout=90)
        row, = json.loads(p.stdout)["results"]
        self.assertEqual(p.returncode, 0, row.get("hook_code", row.get("code")))
        self.assertEqual(row["activation"], "not_observed")
        if approve:
            self.assertEqual(row["hook_completion"], "complete")
            self.assertEqual(row["hook_runtime_reload"],
                             "requested" if "CODEX_THREAD_ID" in self.env else "new_session_required")
        return row["status"]

    def stop_server(self, process):
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def call(self, method, params):
        return request(self.conn, method, params, next(self.sequence))

    def start_server(self):
        endpoint = self.home / "app-server-control/app-server-control.sock"
        endpoint.parent.mkdir(mode=0o700, exist_ok=True)
        self.assertFalse(endpoint.exists() or endpoint.is_symlink())
        server = subprocess.Popen(["codex", "app-server", "--listen", f"unix://{endpoint}"],
                                  env=self.env, cwd=self.repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop_server, server)
        for _ in range(100):
            if endpoint.is_socket():
                break
            time.sleep(0.05)
        self.conn = HookSocket(str(endpoint), 10)
        self.addCleanup(self.conn.close)
        self.sequence = iter(range(1, 100))
        init = self.call("initialize", {"clientInfo": {"name": "fixture", "version": "1"},
                                        "capabilities": {"experimentalApi": True}})
        self.assertEqual(init["codexHome"], str(self.home))
        self.conn.send(b'{"method":"initialized"}', time.monotonic() + 5)

    def thread(self):
        return self.call("thread/start", {"cwd": str(self.repo), "ephemeral": True})["thread"]["id"]

    def observe(self, thread, revision):
        before = self.trace.read_text() if self.trace.exists() else ""
        turn = self.call("turn/start", {"threadId": thread, "input": [{"type": "text", "text": "fixture"}]})["turn"]
        deadline = time.monotonic() + 15
        for _ in range(256):
            event = json.loads(self.conn.receive(deadline))
            if event.get("method") != "hook/completed" or event["params"].get("threadId") != thread:
                continue
            run = event["params"]["run"]
            if revision is None:
                self.assertEqual(run["status"], "failed")
                self.assertIn("plugin contents changed; hook approval required", str(run))
                self.assertEqual(self.trace.read_text(), before)
                self.call("turn/interrupt", {"threadId": thread, "turnId": turn["id"]})
            else:
                self.assertEqual(run["status"], "stopped")
                self.assertEqual(self.trace.read_text(), before + f"{thread} {revision}\n")
            return
        self.fail("Missing fixture hook completion")

    def test_same_version_change_and_unchanged_approval(self):
        self.assertEqual(self.install(), "installed")
        self.start_server()
        caller, sibling = self.thread(), self.thread()
        self.env["CODEX_THREAD_ID"] = caller
        self.observe(caller, "first")
        skill = self.repo / "one/chosen/SKILL.md"
        write(skill, skill.read_text() + "Skill-only edit.\n")
        self.assertEqual(self.install(), "installed")
        self.observe(caller, "first")
        self.observe(sibling, "first")
        self.declare("second")
        self.assertEqual(self.install(update=True), "updated")
        self.observe(caller, "second")
        self.observe(sibling, "second")
        write(skill, skill.read_text() + "Another edit.\n")
        self.assertEqual(self.install(approve=False), "installed")
        self.observe(caller, None)
        self.assertEqual(self.install(), "unchanged")
        for thread in (caller, sibling, self.thread()):
            self.observe(thread, "second")


if __name__ == "__main__":
    unittest.main()
