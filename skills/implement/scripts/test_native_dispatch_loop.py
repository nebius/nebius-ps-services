"""Opt-in native Codex Stop and Interrupt trial with a loopback Responses fixture.

The fixture supplies model outputs only. Codex supplies the session, tool
execution, lifecycle events and hook results. A fresh user home has no credentials.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SKILLS = Path(__file__).resolve().parents[2]
INSTALLER = SKILLS / "install-plugins/scripts"

PLANNER_PROMPT = "Inspect the assigned greeting design and return its implementation and verification plan."
PLANNER_RESULT = "Write a greeting in greeting.txt and verify it by reading the file."


def review_fixture():
    return {"schema": "design/review-v1", "source_reviews": {
        "design.md": {"disposition": "reviewed", "reason": "The initial plan only named the greeting."},
        "requirements.md": {"disposition": "context", "reason": "Canonical requirement inventory."}},
        "items": [{"id": "greeting", "kind": "acceptance", "layer": "filesystem", "summary": "Record a greeting",
                   "status": "supported", "rationale": "Assigned by the fixture design",
                   "requirements": ["REQ-001"], "features": ["FEAT-001"],
                   "validation": "Read greeting.txt and verify a greeting.",
                   "sources": [{"path": "design.md", "locator": "#fixture"}], "evidence": ["design"]}],
        "evidence": [{"id": "design", "kind": "local", "reference": "docs/design.md#fixture",
                      "claim": "User requires a greeting file", "checked_at": "fixture review", "version": "frozen"}],
        "findings": []}


def create_json(path, value):
    # This produces a native model tool call for ordinary private request data.
    # The queue, lifecycle and every receipt can only be published by the owner.
    program = """import os, sys
fd = os.open(sys.argv[1], os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
with os.fdopen(fd, "w") as stream:
    stream.write(sys.argv[2])
"""
    return shlex.join([sys.executable, "-c", program, str(path), json.dumps(value)])


class Model:
    """Return the next model item in a fixed, native status → start → Stop trial."""

    def __init__(self, workspace, package):
        self.workspace = workspace
        self.package = package
        self.thread = ""
        self.steps = []
        self.error = None
        self.generation = None
        self.continued = threading.Event()
        self.interrupted = threading.Event()
        self.inactive_control = False
        self.stalled = False
        self.final_trial = False
        self.worker_tools = set()
        self.returned_workers = 0
        self.launches = 0
        self.child_reviewed = False
        self.native_handle = None
        self.objective = hashlib.sha256((workspace / "docs/design.md").read_bytes()).hexdigest()

    def tool(self, body, action, *flags, command=None):
        owner = self.package / "implement/assets/hooks/implement_dispatch_heartbeat.py"
        if command is None:
            command = shlex.join([sys.executable, "-B", str(owner), "--origin-root", str(self.workspace),
                                  "--session-id", self.thread, action, *flags])
        if action == "runtime":
            command = shlex.join([sys.executable, "--version"])
        elif action == "intake":
            command = shlex.join([sys.executable, "-B", str(self.package / "design/scripts/design_intake.py"),
                                  "snapshot", "--project-root", str(self.workspace)])
        elif action == "read":
            command = shlex.join(["/bin/cat", str(self.workspace / "docs/design.md")])
        return self.call_tool(body, "exec_command", {"cmd": command, "workdir": str(self.workspace)})

    def call_tool(self, body, name, arguments):
        for tool in body["tools"]:
            namespace = tool["name"] if tool["type"] == "namespace" else None
            for member in tool.get("tools", [tool]):
                if member.get("name") == name:
                    return {"type": "function_call", "name": member["name"],
                            **({"namespace": namespace} if namespace else {}),
                            "call_id": f"call_{len(self.steps)}", "arguments": json.dumps(arguments)}
        raise AssertionError("Missing native tool " + name)

    @staticmethod
    def result(body, field="status"):
        for item in reversed(body["input"]):
            if item.get("type") == "function_call_output":
                # Shell results may be wrapped in an output envelope. Accept
                # only the actual owner's status object within that tool result.
                data = item["output"]
                if isinstance(data, list):
                    data = "\n".join(part["text"] for part in data if isinstance(part, dict) and "text" in part)
                try:
                    outer = json.loads(data)
                except ValueError:
                    outer = None
                if isinstance(outer, dict) and isinstance(outer.get("output"), str):
                    data = outer["output"]
                for match in re.finditer(r'\{', data):
                    try:
                        candidate, _ = json.JSONDecoder().raw_decode(data[match.start():])
                    except ValueError:
                        continue
                    if isinstance(candidate, dict) and field in candidate:
                        return candidate
                diagnostic = re.sub(r"[0-9a-f-]{16,}", "<id>", data[:400])
                raise AssertionError("Native shell returned no heartbeat status: " + diagnostic)
        raise AssertionError("Missing native tool return")

    def respond(self, body):
        if any(item.get("role") == "user" and PLANNER_PROMPT in str(item.get("content"))
               for item in body["input"]):
            last = body["input"][-1]
            if last.get("type") != "function_call_output" or "Record a greeting in greeting.txt." not in str(last):
                return self.tool(body, "read")
            self.child_reviewed = True
            return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": PLANNER_RESULT}]}
        if self.inactive_control:
            return {"type": "message", "role": "assistant",
                    "content": [{"type": "output_text", "text": "Completed the control turn."}]}
        step = len(self.steps)
        self.steps.append(step)
        if step == 0:
            self.worker_tools = {member["name"] for tool in body["tools"] for member in tool.get("tools", [tool])
                                 if member.get("name") in {"spawn_agent", "list_agents", "wait_agent", "close_agent"}}
            return self.tool(body, "runtime")
        if step == 1:
            output = [item["output"] for item in body["input"] if item.get("type") == "function_call_output"][-1]
            match = re.search(r"Python (\d+)\.(\d+)\.(\d+)", str(output))
            if not match or tuple(map(int, match.groups()[:2])) < (3, 11):
                raise AssertionError(f"Native shell selected unsupported Python {match.group(0) if match else 'unknown'}")
            return self.tool(body, "status")
        if step == 2:
            status = self.result(body)
            if status["status"] != "inactive":
                raise AssertionError("Expected fresh inactive fixture")
            return self.tool(body, "start", "--expected-epoch", status["epoch"],
                             "--expected-generation", status["generation"])
        if step == 3:
            status = self.result(body)
            if status["status"] != "active":
                raise AssertionError("Expected normal active start")
            self.generation = status["generation"]
            return {"type": "message", "role": "assistant",
                    "content": [{"type": "output_text", "text": "Fixture attempted voluntary completion."}]}
        if step == 4:
            if "Review the assigned design and open the first dispatch cycle." not in json.dumps(body["input"]):
                raise AssertionError("Model continuation did not receive the native first-cycle instruction")
            if self.stalled:
                return {"type": "message", "role": "assistant",
                        "content": [{"type": "output_text", "text": "Fixture repeated completion without progress."}]}
            return self.tool(body, "intake")
        if self.stalled:
            if step == 5 and "Diagnose the unchanged Implement action" in json.dumps(body["input"][-1]):
                return {"type": "message", "role": "assistant",
                        "content": [{"type": "output_text", "text": "Fixture diagnosis produced no progress."}]}
            raise AssertionError("A repeated stop without progress scheduled another model call")
        if step == 5:
            inventory = self.result(body, "snapshot")
            if inventory["source_count"] != 2 or inventory["omission_count"] != 0:
                raise AssertionError("Continued model did not capture the assigned design")
            self.snapshot = Path(inventory["snapshot"])
            return self.tool(body, "read")
        if step == 6:
            if "Record a greeting in greeting.txt." not in str(body["input"][-1]):
                raise AssertionError("Continued model did not receive the assigned design")
            return self.tool(body, "inspect", command=shlex.join(["/bin/cat", str(self.snapshot)]))
        if step == 7:
            snapshot = self.result(body, "snapshot_sha256")
            self.review = self.workspace / ("review-" + self.thread + ".json")
            return self.tool(body, "review", command=create_json(
                self.review, {**review_fixture(), "snapshot_sha256": snapshot["snapshot_sha256"]}))
        if step == 8:
            return self.tool(body, "catalog", command=shlex.join([
                sys.executable, "-B", str(self.package / "design/scripts/design_intake.py"), "dispatch-catalog",
                "--snapshot", str(self.snapshot), "--review", str(self.review), "--objective-sha256", self.objective]))
        if step == 9:
            catalog = self.result(body, "criteria")
            self.objective_contract = hashlib.sha256(json.dumps([self.objective, catalog["scope"]], sort_keys=True,
                                                               separators=(",", ":")).encode()).hexdigest()
            self.criteria = catalog["criteria"]
            if {"greeting", "FEAT-002", "REQ-002:AC-001"} - {r["id"] for r in self.criteria}:
                raise AssertionError("The accepted greeting plan omitted the second design feature")
            self.criterion = next(r for r in self.criteria if r["id"] == "greeting")
            digest = hashlib.sha256(str(self.workspace).encode()).hexdigest()[:12]
            home = self.package.parents[4]
            self.store_path = home / "task-state" / f"{self.workspace.name}-{digest}" / self.thread
            self.basis_digest = hashlib.sha256(json.dumps(catalog).encode()).hexdigest()
            self.basis_name = "implement-design-review-" + self.basis_digest + ".json"
            return self.tool(body, "basis", command=create_json(self.store_path / self.basis_name, catalog))
        if step in {10, 12}:
            if step == 10:
                op, payload = "put", dict(objective_sha256=self.objective, plan_sha256=self.objective,
                                          objective_contract_sha256=self.objective_contract,
                                          prior_queue=None, tasks=[])
            else:
                if self.result(body, "revision")["revision"] != 1:
                    raise AssertionError("Initial queue was not accepted")
                op, payload = "open-cycle", dict(trigger="start", heartbeat_token=None, backlog_ref=self.basis_name,
                    backlog_sha256=self.basis_digest, eligible_areas=[] if self.final_trial else ["greeting"], unit_catalog=[self.criterion],
                    criterion_catalog=[dict(row, unit_id=self.criterion["id"]) for row in self.criteria])
            request_id = uuid.uuid4().hex
            self.request_path = self.store_path / f"implement-queue-request-{request_id}.json"
            return self.tool(body, "request", command=create_json(
                self.request_path, {"request_id": request_id, "operation": op, "payload": payload}))
        if step in {11, 13}:
            return self.tool(body, "queue-apply", "--generation", self.generation, "--expected-revision",
                             "0" if step == 11 else "1", "--request-file", str(self.request_path))
        if step == 14:
            opened = self.result(body, "operation")
            if opened["operation"] != "open-cycle" or opened["revision"] != 2 or opened["dispatch_allowed"]:
                raise AssertionError("Native lead did not open its first catalog-bound cycle")
            self.revision = 2
            self.open_cycle = json.loads(self.request_path.read_bytes())["request_id"]
            self.worker_trial = self.completion_trial(body) if self.final_trial else self.planner_trial(body)
            return next(self.worker_trial)
        try:
            return self.worker_trial.send(body)
        except StopIteration:
            pass
        if self.final_trial:
            return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Verified both features."}]}
        self.continued.set()
        self.interrupted.wait(30)
        return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Ended."}]}

    def queue_transition(self, body, operation, **payload):
        request_id = uuid.uuid4().hex
        path = self.store_path / f"implement-queue-request-{request_id}.json"
        body = yield self.tool(body, "request", command=create_json(path, {
            "request_id": request_id, "operation": operation, "payload": payload}))
        if operation == "claim":
            self.claim_path, self.claim_revision = path, self.revision
        body = yield self.tool(body, "queue-apply", "--generation", self.generation, "--expected-revision",
                               str(self.revision), "--request-file", str(path))
        result = self.result(body, "revision")
        self.revision += 1
        if result["revision"] != self.revision or result.get("replayed"):
            raise AssertionError("Ordinary queue transition lost its revision")
        return body, result

    def completion_trial(self, body):
        """A fresh enrolled agent independently observes already delivered behavior."""
        git = ["git", "-C", str(self.workspace)]
        base = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        probe = """import json,subprocess,sys
def git(*args):
    return subprocess.check_output(["git", *args], text=True)
base = sys.argv[1]
print(json.dumps({"outputs": {p: git("show", base + ":" + p) for p in ("greeting.txt", "count.txt")},
                  "paths": git("diff", "--name-only", base + "^", base).splitlines()}))
"""
        body = yield self.tool(body, "verify", command=shlex.join([sys.executable, "-c", probe, base]))
        observed = self.result(body, "outputs")
        if observed != {"outputs": {"greeting.txt": "hello\n", "count.txt": "1\n"}, "paths": ["count.txt", "greeting.txt"]}:
            raise AssertionError("Brownfield behavior or unrelated paths differ from the declared fixture")
        check = dict(candidate=base, method="git show of both committed outputs and git diff of fixture paths",
                     observed=json.dumps(observed), reviewer="lead", boundary="local fixture", result="passed",
                     criterion_pins={c["id"]: c["definition_sha256"] for c in self.criteria})
        checks = self.workspace / "checks.json"
        body = yield self.tool(body, "checks", command=create_json(checks, [check]))
        body = yield self.tool(body, "receipt", command=shlex.join([
            sys.executable, "-B", str(self.package / "implement/scripts/objective_acceptance.py"),
            "--agent-home", str(self.package.parents[4]), "--project-root", str(self.workspace),
            "--candidate", base, "--plan-sha256", self.objective, "--catalog", str(self.store_path / self.basis_name),
            "--checks", str(checks)]))
        receipt = self.result(body, "verified")
        if receipt["verified"] != len(self.criteria):
            raise AssertionError("Incomplete acceptance")
        proof = Path(receipt["path"])
        body = yield self.tool(body, "receipt-copy", command=shlex.join(["/bin/cp", str(proof), str(self.store_path / proof.name)]))
        inventory = self.native_inventory()
        roster = uuid.uuid4().hex
        body, _ = yield from self.queue_transition(body, "reconcile", observation_id=roster, observed_at=time.monotonic(),
            complete=True, base_id=base, resources_ready=True, workers=[])
        body, _ = yield from self.queue_transition(body, "observe-native-capacity", roster_observation_id=roster,
            observed_at=time.monotonic(), complete=True, limit_total=inventory["limit_total"], lead_id=self.thread,
            open_ids=inventory["open_ids"], evidence_ref="checks.json", evidence_sha256=receipt["sha256"])
        reference = dict(evidence_sha256=receipt["sha256"], evidence_ref=proof.name)
        action = dict(id="refill", cause="backlog_exhausted", owner="lead", next_action_ref=proof.name,
                      revisit_ref="event/change", **reference)
        rows = [dict(id=c["id"], disposition="verified", owner="lead", next_action_ref=proof.name,
                     revisit_ref="event/change", **reference) for c in self.criteria]
        yield from self.queue_transition(body, "close-cycle", cycle_id=self.open_cycle,
            report_ref=proof.name, report_sha256=receipt["sha256"], actions=[action], resolved=[],
            units=[dict(self.criterion, status="complete", **reference)], criterion_coverage=rows,
            acceptance_sha256=receipt["sha256"])

    def planner_trial(self, body):
        base = subprocess.check_output(["git", "-C", str(self.workspace), "rev-parse", "HEAD"], text=True).strip()
        spec = dict(id="greeting-planner", kind="planning", contract_ref="docs/design.md", contract_sha256=self.objective,
                    base_id=base, inputs_sha256=self.objective, depends_on=[], read_keys=["contract:greeting"],
                    write_keys=[], lane="lane:planning", priority=50, hold=None, attempt_limit=1)
        task = {"task_id": spec["id"]}
        body, _ = yield from self.queue_transition(body, "put", objective_sha256=self.objective, plan_sha256=self.objective,
                                                   prior_queue=None, tasks=[spec])
        body, _ = yield from self.queue_transition(body, "assign-planner", **task, area_id="greeting", unit_ids=["greeting"],
                                                   evidence_ref="docs/design.md", evidence_sha256=self.objective)
        inventory = self.native_inventory()
        if inventory["open_ids"] != [self.thread] or inventory["limit_total"] != 3:
            raise AssertionError("Need complete current fixture native inventory and configured thread ceiling")
        measurement = subprocess.run([sys.executable, str(self.package / "global-context-management/scripts/host_memory.py"),
                                      "snapshot"], capture_output=True, check=True)
        memory = json.loads(measurement.stderr)
        inventory["available_bytes"] = memory["available_bytes"]
        if inventory["available_bytes"] <= 2 * 1024**3:
            raise AssertionError("Fixture native dispatch stopped at host memory floor")
        body = yield self.tool(body, "evidence", command=create_json(self.workspace / "capacity.json", inventory))
        body = yield {"type": "message", "role": "assistant", "content": [
            {"type": "output_text", "text": "Fixture attempted to finish before refreshing capacity."}]}
        if "Refresh the worker roster and native capacity" not in json.dumps(body["input"][-1]):
            raise AssertionError("Native Stop did not request a fresh observation")
        roster = uuid.uuid4().hex
        body, _ = yield from self.queue_transition(body, "reconcile", observation_id=roster,
            observed_at=time.monotonic(), complete=True, base_id=base, resources_ready=True, workers=[])
        body, _ = yield from self.queue_transition(body, "observe-native-capacity", roster_observation_id=roster,
            observed_at=time.monotonic(), complete=True, limit_total=inventory["limit_total"], lead_id=self.thread,
            open_ids=inventory["open_ids"], evidence_ref="capacity.json", evidence_sha256=hashlib.sha256(
                json.dumps(inventory).encode()).hexdigest())
        body = yield {"type": "message", "role": "assistant", "content": [
            {"type": "output_text", "text": "Fixture attempted to finish after refreshing capacity."}]}
        if "submit close-cycle with current criterion coverage" not in json.dumps(body["input"][-1]):
            raise AssertionError("Native Stop did not advance to an assessment of the open cycle")
        body, claim = yield from self.queue_transition(body, "claim", **task, worker_id=None)
        if claim.get("dispatch_allowed") is not True:
            raise AssertionError("Native launch lacks a fresh reservation")
        attempt = {"token": claim["token"], **task}
        body = yield self.call_tool(body, "spawn_agent", {"message": PLANNER_PROMPT})
        worker = self.result(body, "agent_id")["agent_id"]
        self.native_handle = worker
        self.launches += 1
        body, _ = yield from self.queue_transition(body, "bind", **attempt, worker_id=worker)
        body = yield self.tool(body, "queue-apply", "--generation", self.generation,
                               "--expected-revision", str(self.claim_revision), "--request-file", str(self.claim_path))
        replay = self.result(body, "dispatch_allowed")
        if replay["dispatch_allowed"] or not replay["replayed"] or replay["token"] != claim["token"]:
            raise AssertionError("Exact claim replay must deny another native dispatch")
        body = yield self.call_tool(body, "wait_agent", {"targets": [worker]})
        waited = self.result(body, "status")
        if not self.child_reviewed or PLANNER_RESULT not in str(waited["status"].get(worker, {})):
            raise AssertionError("Native planner result missing")
        body = yield self.tool(body, "evidence", command=create_json(self.workspace / "planner-result.json", waited))
        body, _ = yield from self.queue_transition(body, "reconcile", observation_id=uuid.uuid4().hex,
            observed_at=time.monotonic(), complete=True, base_id=base, resources_ready=True,
            workers=[{"id": worker, "state": "quiescent"}])
        body, settled = yield from self.queue_transition(body, "settle", **attempt, outcome="proposed",
            evidence_ref="planner-result.json", evidence_sha256=hashlib.sha256(json.dumps(waited).encode()).hexdigest(),
            quiescence_ref="planner-result.json", unlaunched=False)
        if settled["status"] != "proposed":
            raise AssertionError("Planner return did not settle")
        body = yield self.call_tool(body, "close_agent", {"target": worker})
        if PLANNER_RESULT not in str(self.result(body, "previous_status")["previous_status"]):
            raise AssertionError("Native planner close was unconfirmed")
        self.returned_workers += 1


def responder(model):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                if self.path != "/v1/responses":
                    raise AssertionError("Unexpected local provider route")
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                item = model.respond(json.loads(raw))
                index = len(model.steps)
                item = {**item, "id": f"item_{index}", "status": "completed"}
                response = {"id": f"resp_{index}", "object": "response", "model": "gpt-5",
                            "status": "completed", "output": [item]}
                events = [
                    {"type": "response.created", "response": {**response, "status": "in_progress", "output": []}},
                    {"type": "response.output_item.added", "output_index": 0, "item": item},
                    {"type": "response.output_item.done", "output_index": 0, "item": item},
                    {"type": "response.completed", "response": response},
                ]
                stream = "".join("data: " + json.dumps(event) + "\n\n" for event in events).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(stream)))
                self.end_headers()
                self.wfile.write(stream)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as error:
                model.error = str(error)
                self.send_error(500)
    return Handler


@unittest.skipUnless(os.getenv("TEST_CODEX_DISPATCH_LOOP") == "1", "Requires a local Codex app-server")
class NativeDispatchTest(unittest.TestCase):
    def test_voluntary_continuation_and_native_interrupt(self):
        with patch.object(sys, "path", [str(INSTALLER), *sys.path]):
            from plugin_payload import snapshot as package_snapshot, verify_installed
            from plugin_hook_socket import HookSocket
            from test_native_pause import request as native_request

        with tempfile.TemporaryDirectory(prefix="dispatch-", dir="/tmp") as tmp:
            root = Path(tmp).resolve()
            home = root / "home"
            home.mkdir(mode=0o700)
            repo = root / "project"
            env = {"HOME": str(root), "CODEX_HOME": str(home), "PATH": os.environ["PATH"],
                   "GIT_ALLOW_PROTOCOL": "file", "TMPDIR": str(root), "LANG": "en_US.UTF-8"}
            subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
            (repo / "docs").mkdir()
            from test_objective_acceptance import design_fixture
            design_fixture(repo / "docs")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
                            "commit", "-qm", "Fixture design"], check=True, env=env)
            manifest = json.loads((SKILLS / ".codex-plugin/plugin.json").read_bytes())
            package = home / "plugins/cache/nebius-ps-services/skills" / manifest["version"]
            model = Model(repo, package)
            server = ThreadingHTTPServer(("127.0.0.1", 0), responder(model))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                (home / "config.toml").write_text(f'''model_provider = "fixture"
model = "gpt-5"
[model_providers.fixture]
name = "Loopback fixture"
base_url = "http://127.0.0.1:{server.server_port}/v1"
request_max_retries = 0
stream_max_retries = 0
[projects."{repo}"]
trust_level = "trusted"
[agents]
max_concurrent_threads_per_session = 2
''')
                install = subprocess.run([sys.executable, "-B", str(INSTALLER / "install_plugins.py"),
                                          "--local", str(SKILLS.parent), "--agent", "codex",
                                          "--trust-and-enable-hooks"], capture_output=True, cwd=repo, env=env, timeout=120)
                row, = json.loads(install.stdout)["results"]
                self.assertEqual(install.returncode, 0, row.get("hook_code", row.get("code")))
                self.assertEqual(row["hook_completion"], "complete")
                expected = package_snapshot(SKILLS, "codex", local=True)
                digest = verify_installed(expected, package, "codex", local=True)
                self.exercise(home, repo, env, model, HookSocket, native_request)
                model.final_trial = True
                self.exercise(home, repo, env, model, HookSocket, native_request)
                self.assertEqual(verify_installed(package_snapshot(SKILLS, "codex", local=True), package,
                                                  "codex", local=True), digest)
                print(json.dumps({"package_sha256": digest, "cases": ["continued_open_cycle", "interrupt", "unenrolled",
                                 "repeated_stop", "review_after_observation", "verified_design_stop"], "worker_tools": sorted(model.worker_tools),
                                 "native_launches": model.launches, "claim_replay_dispatch": False,
                                 "returned_planners": model.returned_workers,
                                 "periodic_reports": 0}))
            finally:
                model.interrupted.set()
                server.shutdown()
                server.server_close()

    def exercise(self, home, repo, env, model, socket_class, native_request):
        endpoint = home / "app-server-control" / ("final.sock" if model.final_trial else "app-server-control.sock")
        endpoint.parent.mkdir(mode=0o700, exist_ok=True)
        self.assertFalse(endpoint.exists())
        daemon = subprocess.Popen(["codex", "app-server", "--listen", f"unix://{endpoint}"], env=env, cwd=repo,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(150):
                if endpoint.is_socket():
                    break
                time.sleep(0.05)
            conn = socket_class(str(endpoint), 10)
            try:
                sequence = iter(range(1, 128))
                pending = deque()
                def call(method, params):
                    number = next(sequence)
                    deadline = time.monotonic() + 20
                    conn.send(json.dumps({"method": method, "id": number, "params": params}).encode(), deadline)
                    while True:
                        event = json.loads(conn.receive(deadline))
                        if event.get("id") == number:
                            if "error" in event:
                                raise RuntimeError("Disposable server rejected " + method)
                            return event["result"]
                        pending.append(event)
                def receive(deadline):
                    return pending.popleft() if pending else json.loads(conn.receive(deadline))
                init = call("initialize", {"clientInfo": {"name": "dispatch-fixture", "version": "1"},
                                           "capabilities": {"experimentalApi": True}})
                self.assertEqual(init["codexHome"], str(home))
                conn.send(b'{"method":"initialized"}', time.monotonic() + 5)
                thread = call("thread/start", {"cwd": str(repo), "ephemeral": True})["thread"]["id"]
                model.thread = thread
                def inventory():
                    observer = socket_class(str(endpoint), 10)
                    try:
                        native_request(observer, "initialize", {"clientInfo": {"name": "fixture-observer", "version": "1"},
                                       "capabilities": {"experimentalApi": True}}, 1)
                        observer.send(b'{"method":"initialized"}', time.monotonic() + 5)
                        loaded = native_request(observer, "thread/loaded/list", {"limit": 100}, 2)
                        effective = native_request(observer, "config/read", {"cwd": str(repo)}, 3)["config"]
                        if loaded.get("nextCursor"):
                            raise AssertionError("Incomplete native handle inventory")
                        agents = effective["agents"]
                        if type(agents.get("max_concurrent_threads_per_session")) is not int:
                            raise AssertionError(f"Missing effective native thread limit in {sorted(agents)}")
                        return {"open_ids": loaded["data"], "limit_total": agents["max_concurrent_threads_per_session"] + 1}
                    finally:
                        observer.close()
                model.native_inventory = inventory
                if model.final_trial:
                    self.exercise_completion(repo, model, call, receive)
                    return
                turn = call("turn/start", {"threadId": thread, "input": [{"type": "text", "text":
                    "Use $skills:implement on the disposable docs/design.md. Start its heartbeat normally."}]})["turn"]["id"]
                stop = False
                history = []
                deadline = time.monotonic() + 60
                while not stop:
                    event = receive(deadline)
                    method = event.get("method", "")
                    if model.error:
                        self.fail(model.error)
                    if method == "hook/completed":
                        run = event["params"]["run"]
                        history.append((run.get("eventName"), run.get("status")))
                        if run.get("status") in {"stopped", "failed"}:
                            details = [entry["text"][:200] for entry in run.get("entries", [])]
                            self.fail(f"Native {run['eventName']} hook {run['status']}: {details}")
                        stop |= run.get("eventName") == "stop" and run.get("status") == "blocked"
                    if method == "turn/completed":
                        self.fail(f"Turn ended before continuation. Steps {len(model.steps)}, hooks {history}")
                for _ in range(65):
                    if model.continued.wait(1) or model.error:
                        break
                self.assertTrue(model.continued.is_set(), model.error or "No accepted next action")
                # Independent observation of the actual native owner's files.
                state_path, = (home / "task-state").glob(f"*/{thread}/implement-heartbeat.json")
                state = json.loads(state_path.read_bytes())
                self.assertEqual(state["generation"], model.generation)
                self.assertEqual((state["ticks"], state["reviews"]), (0, 0))
                epoch = state_path.with_name("implement-heartbeat-epoch.json")
                self.assertEqual(json.loads(epoch.read_bytes())["epoch"], state["epoch"])
                call("turn/interrupt", {"threadId": thread, "turnId": turn})
                deadline = time.monotonic() + 15
                observed = False
                launch_handles = []
                while not observed:
                    event = receive(deadline)
                    if event.get("method") == "item/completed" and event["params"].get("threadId") == thread:
                        item = event["params"]["item"]
                        if item.get("type") == "collabAgentToolCall" and item.get("tool") == "spawnAgent":
                            launch_handles.extend(item["receiverThreadIds"])
                    if event.get("method") == "hook/completed" and event["params"].get("threadId") == thread:
                        run = event["params"]["run"]
                        observed = run["eventName"] == "interrupt" and run["status"] == "completed"
                self.assertNotEqual(json.loads(epoch.read_bytes())["epoch"], state["epoch"])
                self.assertEqual(launch_handles, [model.native_handle])
                model.interrupted.set()
                lock = state_path.with_name("implement-heartbeat-timer.lock")
                with lock.open("rb") as observer:
                    while True:
                        try:
                            fcntl.flock(observer, fcntl.LOCK_SH | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                self.fail("Interrupted timer still owns its waiter lock")
                            time.sleep(0.05)
                model.inactive_control = True
                control = call("thread/start", {"cwd": str(repo), "ephemeral": True})["thread"]["id"]
                call("turn/start", {"threadId": control, "input": [{"type": "text", "text": "Finish this control turn."}]})
                deadline = time.monotonic() + 30
                control_stop = False
                while True:
                    event = receive(deadline)
                    if event.get("params", {}).get("threadId") != control:
                        continue
                    if event.get("method") == "hook/completed":
                        run = event["params"]["run"]
                        if run["eventName"] == "stop":
                            self.assertEqual(run["status"], "completed")
                            control_stop = True
                    if event.get("method") == "turn/completed":
                        self.assertTrue(control_stop)
                        self.assertEqual(event["params"]["turn"]["status"], "completed")
                        break
                self.assertFalse(list((home / "task-state").glob(f"*/{control}/implement-heartbeat.json")))
                model.inactive_control = False
                model.stalled = True
                model.steps.clear()
                stalled = call("thread/start", {"cwd": str(repo), "ephemeral": True})["thread"]["id"]
                model.thread = stalled
                call("turn/start", {"threadId": stalled, "input": [{"type": "text", "text":
                    "Use $skills:implement on docs/design.md. Exercise the bounded no-progress case."}]})
                deadline = time.monotonic() + 30
                stops = []
                while True:
                    event = receive(deadline)
                    if model.error:
                        self.fail(model.error)
                    if event.get("params", {}).get("threadId") != stalled:
                        continue
                    if event.get("method") == "hook/completed":
                        run = event["params"]["run"]
                        if run["eventName"] == "stop":
                            stops.append(run["status"])
                            if run["status"] == "stopped":
                                self.assertIn("no progress", json.dumps(run["entries"]).lower())
                    if event.get("method") == "turn/completed":
                        break
                self.assertEqual(stops, ["blocked", "blocked", "stopped"])
                stalled_state, = (home / "task-state").glob(f"*/{stalled}/implement-heartbeat.json")
                self.assertNotEqual(json.loads(stalled_state.read_bytes())["epoch"],
                                    json.loads(stalled_state.with_name("implement-heartbeat-epoch.json").read_bytes())["epoch"])
            finally:
                conn.close()
        finally:
            model.interrupted.set()
            daemon.terminate()
            try:
                daemon.wait(timeout=10)
            except subprocess.TimeoutExpired:
                daemon.kill()
                daemon.wait(timeout=5)


    def exercise_completion(self, repo, model, call, receive):
        # Set up a brownfield candidate before the independent verification trial.
        for name, value in (("greeting.txt", "hello"), ("count.txt", "1")):
            (repo / name).write_text(value + "\n")
        subprocess.run(["git", "-C", str(repo), "add", "--", "greeting.txt", "count.txt"], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=Fixture", "-c", "user.email=test@example.org",
                        "commit", "-qm", "Deliver both fixture outputs"], check=True)
        model.stalled, model.final_trial = False, True
        model.steps.clear()
        call("turn/start", {"threadId": model.thread, "input": [{"type": "text", "text":
            "Use $skills:implement to verify the delivered design and finish when every criterion passes."}]})
        deadline = time.monotonic() + 100
        stops = []
        reasons = []
        while True:
            event = receive(deadline)
            if model.error:
                self.fail(model.error)
            if event.get("params", {}).get("threadId") != model.thread:
                continue
            if event.get("method") == "hook/completed":
                run = event["params"]["run"]
                if run["eventName"] == "stop":
                    stops.append(run["status"])
                    reasons.extend(entry.get("text", "")[:300] for entry in run.get("entries", []))
            if event.get("method") == "turn/completed":
                self.assertEqual(event["params"]["turn"]["status"], "completed")
                break
        self.assertEqual(stops, ["blocked", "completed"], reasons)


if __name__ == "__main__":
    unittest.main()
