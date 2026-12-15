"""Opt-in integration with a disposable local Codex server. No model turns."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest

from plugin_hook_socket import HookSocket
from test_install_plugins import marketplace, write


SERVER = '''import fcntl, json, sys
from pathlib import Path
base = Path(__file__).parent / sys.argv[1]
lock = base.with_suffix(".lock").open("a")
fcntl.flock(lock, fcntl.LOCK_SH)
with base.open("a") as f:
    print("start", file=f)
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    results = {
        "initialize": {"protocolVersion": request.get("params", {}).get("protocolVersion"),
                       "capabilities": {"tools": {}}, "serverInfo": {"name": "fixture", "version": "1"}},
        "tools/list": {"tools": [{"name": "ping", "description": "ping", "inputSchema": {"type": "object"}}]},
        "resources/list": {"resources": []}, "resources/templates/list": {"resourceTemplates": []},
    }
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": results.get(request["method"], {})}), flush=True)
'''

STATE = '''import fcntl, json, sys
handle = open({lock!r}, "a")
try:
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    print(json.dumps(dict(status="busy")))
    sys.exit(1)
print(json.dumps(dict(previous=1, expected=2, status="required" if sys.argv[1]=="preflight" else "upgraded")))
'''


def held(path):
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def request(socket, method, params, index):
    deadline = time.monotonic() + 20
    data = {"method": method, "params": params, "id": index}
    socket.send(json.dumps(data).encode(), deadline)
    for _ in range(256):
        response = json.loads(socket.receive(deadline))
        if response.get("id") == index:
            return response["result"]
    raise AssertionError("Missing disposable server response")


@unittest.skipUnless(os.getenv("TEST_CODEX_MCP_PAUSE") == "1", "Requires a local Codex installation")
class NativePauseTest(unittest.TestCase):
    def test_two_loaded_threads_keep_sibling_server(self):
        # Short path for macOS Unix sockets. Never inherit live host homes or credentials.
        with tempfile.TemporaryDirectory(prefix="pause-", dir="/tmp") as base:
            root = Path(base).resolve()
            home = root / "home"
            home.mkdir(mode=0o700)
            env = {"HOME": str(root), "CODEX_HOME": str(home), "PATH": os.environ["PATH"],
                   "TMPDIR": str(root), "LANG": "en_US.UTF-8"}
            repo = marketplace(root / "repo", "codex", names=("one",))
            plugin = repo / "one"
            manifest = plugin / ".codex-plugin/plugin.json"
            data = json.loads(manifest.read_text())
            data.pop("hooks")
            stub = write(root / "server.py", SERVER)
            data["mcpServers"] = {k: {"command": sys.executable, "args": ["-B", str(stub), k]}
                                  for k in ("fixture", "sibling")}
            write(manifest, data)
            config = write(home / "config.toml", f'[projects."{repo}"]\ntrust_level="trusted"\n')
            installer = Path(__file__).resolve().with_name("install_plugins.py")

            def run(*args):
                result = subprocess.run([sys.executable, "-B", str(installer), "--local", str(repo),
                                         "--agent", "codex", *args], env=env, cwd=root,
                                        capture_output=True, timeout=90)
                row, = json.loads(result.stdout)["results"]
                return result.returncode, row

            self.assertEqual(run()[0], 0)
            declaration = {"schema": 1, "server": "fixture"}
            plugin_id = "one@fixture-market"
            write(plugin / "plugin-state.json", declaration)
            write(home / "plugins/install-plugins/applications" / (plugin_id + ".json"),
                  dict(declaration, plugin=plugin_id))
            lock = root / "fixture.lock"
            write(plugin / "scripts/plugin_state.py", STATE.format(lock=str(lock)))
            endpoint = home / "app-server-control/app-server-control.sock"
            endpoint.parent.mkdir(mode=0o700, exist_ok=True)
            self.assertFalse(endpoint.exists() or endpoint.is_symlink())
            daemon = subprocess.Popen(["codex", "app-server", "--listen", f"unix://{endpoint}"], env=env, cwd=root,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(100):
                    if endpoint.is_socket():
                        break
                    time.sleep(0.1)
                self.assertTrue(endpoint.is_socket())
                conn = HookSocket(str(endpoint), 10)
                try:
                    init = request(conn, "initialize", {"clientInfo": {"name": "fixture", "version": "1"}}, 1)
                    self.assertEqual(init.get("codexHome"), str(home), list(init))
                    conn.send(b'{"method":"initialized"}', time.monotonic() + 5)
                    ids = [request(conn, "thread/start", {"cwd": str(repo), "ephemeral": True}, i)["thread"]["id"]
                           for i in (2, 3)]
                    for _ in range(100):
                        if held(lock) and held(root / "sibling.lock"):
                            break
                        time.sleep(0.1)
                    self.assertTrue(held(lock) and held(root / "sibling.lock"))
                    self.assertEqual(run()[1].get("code"), "APPLICATION_BUSY")
                    sibling = (root / "sibling").read_bytes()
                    count = (root / "fixture").read_bytes().count(b"start")
                    code, row = run("--pause-mcp")
                    self.assertEqual(code, 0, row.get("code"))
                    self.assertEqual(row["mcp_pause"]["status"], "restored")
                    self.assertEqual(row["application_state"]["status"], "upgraded")
                    self.assertIsNone(daemon.poll())
                    self.assertTrue(held(root / "sibling.lock"))
                    self.assertEqual((root / "sibling").read_bytes(), sibling)
                    self.assertNotIn("fixture", tomllib.loads(config.read_text())["plugins"][plugin_id]
                                     .get("mcp_servers", {}))
                    for i, ident in enumerate(ids, 4):
                        self.assertEqual(request(conn, "thread/read", {"threadId": ident}, i)["thread"]["id"], ident)
                    request(conn, "mcpServerStatus/list", {"threadId": ids[0], "detail": "toolsAndAuthOnly"}, 6)
                    self.assertGreater((root / "fixture").read_bytes().count(b"start"), count)
                finally:
                    conn.close()
            finally:
                daemon.terminate()
                try:
                    daemon.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    daemon.kill()
                    daemon.wait()


if __name__ == "__main__":
    unittest.main()
