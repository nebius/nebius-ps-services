"""Behavioral checks for native admission, evidence and streaming isolation."""

import copy
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
import json
import os
import socket
from pathlib import Path
import tempfile
import threading
import time
import unittest

from native_harness import (
    assertions,
    freeze,
    make_receipt,
    observe,
    preservation,
    terminal,
)
from plan_matrix import expand
from project_context import validate_catalog
from tsc_support.native_contract import (
    admit,
    effective,
    validate_native,
    validate_scenarios,
)
from tsc_support.native_relay import Ledger, Relay, prepare_request
from tsc_support.suite_contracts import assess_receipt


def config(harness="codex"):
    return dict(
        harness=harness,
        image="sha256:" + "1" * 64,
        platform="linux/arm64",
        cli_version="codex-cli 0.172.0"
        if harness == "codex"
        else "2.1.325 (Claude Code)",
        model="fixture-model",
        api_base_url="https://provider.example/v1"
        if harness == "codex"
        else "https://provider.example",
        api_token_env="MODEL_API_KEY",
        api_auth="bearer" if harness == "codex" else "x-api-key",
        model_max_output_tokens=512,
        provider_options={},
        permissions={"sandbox": "workspace-write"}
        if harness == "codex"
        else {"allowed_tools": ["Read", "Write", "Bash(python3 *)"]},
        limits=dict(
            scenario_seconds=10,
            request_seconds=3,
            idle_seconds=2,
            requests=10,
            request_bytes=32768,
            response_bytes=65536,
            total_request_bytes=65536,
            trace_bytes=65536,
            memory_mb=512,
            pids=128,
            cpus=1,
        ),
    )


def scenario():
    return dict(
        id="skill-load",
        prompt="prompt.txt",
        workspace=["skill/SKILL.md"],
        oracle=["verify.py"],
        verifier=["python3", "-I", "/oracle/verify.py"],
        writable_paths=["out"],
        assertions=["output"],
    )


def profile():
    return {
        "schema": "test-software-in-container.profile.v2",
        "native": config(),
        "suites": {
            "agent": {
                "kind": "integration",
                "purpose": "Native skill behavior",
                "origin": "fixtures",
                "operations": ["test"],
                "test_targets": ["source"],
                "native_scenarios": [scenario()],
            }
        },
        "default_suites": {"source": ["agent"]},
    }


class Contracts(unittest.TestCase):
    def test_absolute_and_combined_inline_setup_is_rejected(self):
        for command in [
            ["/bin/sh", "-c", "echo unsafe"],
            ["/bin/bash", "-lc", "echo unsafe"],
            ["bash", "--command=echo unsafe"],
            ["/usr/bin/python3", "-I", "-c", "print('unsafe')"],
            ["python3", "-Ic", "print('unsafe')"],
            ["bash", "--rcfile", "/work/bashrc", "-lc", "echo unsafe"],
            ["python3", "-W", "ignore", "-cprint('unsafe')"],
        ]:
            with self.subTest(command=command), self.assertRaises(ValueError):
                validate_scenarios([dict(scenario(), setup=[command])])
        for command in [
            ["/bin/bash", "/work/setup.sh", "-c", "script argument"],
            ["/usr/bin/python3", "-I", "/work/setup.py"],
            ["python3", "-Wignore::DeprecationWarning", "/work/setup.py"],
            ["bash", "-O", "checkwinsize", "/work/setup.sh"],
        ]:
            validate_scenarios([dict(scenario(), setup=[command])])

    def test_no_implicit_inference(self):
        p = profile()
        validate_catalog(p)
        with self.assertRaisesRegex(ValueError, "requires --harness"):
            admit(p, None, ["test"], "source", ["agent"])
        for ops, target in [(["install"], None), (["test"], "installed")]:
            with self.assertRaises(ValueError):
                admit(p, "codex", ops, target, ["agent"])

    def test_flags_are_names_and_overrides_not_secrets(self):
        p = profile()
        self.assertEqual(
            effective(p, "codex", {"model": "override"})["model"], "override"
        )
        for token in [
            "$MODEL_API_KEY",
            "tf-testing-api-key",
            "literal.key",
            "",
            "KEY=value",
        ]:
            with self.subTest(token=token), self.assertRaises(ValueError):
                effective(p, "codex", {"api_token_env": token})
        with self.assertRaises(ValueError):
            effective(p, "claude")
        with self.assertRaises(ValueError):
            validate_native(dict(config(), api_token="secret"))

    def test_unsupported_options_and_missing_limits(self):
        for change in [
            dict(model_max_output_tokens=0),
            dict(model_context_tokens=True),
            dict(limits={}),
            dict(provider_options={"temperature": 1}),
            dict(api_base_url="https://user:secret@provider.example"),
            dict(api_base_url="http://provider.example"),
            dict(api_base_url="https://provider.example?api_key=x"),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_native(dict(config(), **change))

    def test_scenario_is_frozen_argv_and_exact_ids(self):
        for change in [
            dict(prompt="../outside"),
            dict(workspace=["/absolute"]),
            dict(verifier=["bash", "-c", "echo pass"]),
            dict(assertions=["a", "a"]),
            dict(writable_paths=["out", "out/sub"]),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_scenarios([dict(scenario(), **change)])
        for data in [
            {"assertions": []},
            {"assertions": [{"id": "other", "status": "PASS"}]},
            {"assertions": [{"id": "output", "status": "PASS"}] * 2},
        ]:
            with self.assertRaises(ValueError):
                assertions(json.dumps(data), ["output"])

    def test_freeze_binds_model_and_verifier_to_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "skill").mkdir()
            (root / "skill/SKILL.md").write_text("Read the task.")
            (root / "prompt.txt").write_text("Use the skill.")
            (root / "verify.py").write_text("print('verification')")
            results = []
            for i, model in enumerate(["fixture-model", "other"]):
                out = root / str(i)
                out.mkdir()
                p, plan = freeze(
                    root, profile(), dict(config(), model=model), ["agent"], out
                )
                self.assertFalse(plan["cases"][0]["blockers"])
                results.append(plan["cases"][0]["inputs"]["harness_sha256"])
                with self.assertRaises(ValueError):
                    expand(p, suites=["agent"])
                self.assertEqual(expand(p, suites=["agent"], harness="codex"), plan)
            self.assertNotEqual(*results)
            (root / "verify.py").write_text("changed")
            out = root / "changed"
            out.mkdir()
            _, plan = freeze(root, profile(), config(), ["agent"], out)
            self.assertNotEqual(
                results[0], plan["cases"][0]["inputs"]["harness_sha256"]
            )

    def test_missing_assertions_never_pass_neutral_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "skill").mkdir()
            for f in ["prompt.txt", "verify.py", "skill/SKILL.md"]:
                (root / f).write_text("fixture")
            out = root / "out"
            out.mkdir()
            p, plan = freeze(root, profile(), config(), ["agent"], out)
            suite = p["suites"]["agent"]
            e = {"id": "skill-load", "state": "INCOMPLETE", "source_access": True}
            r = make_receipt(suite, [e], plan["cases"][0], plan)
            self.assertEqual(
                assess_receipt(suite, r, "source", plan["bundle_sha256"])["status"],
                "INCOMPLETE",
            )
            e.update(state="FAIL", verification={})
            r = make_receipt(suite, [e], plan["cases"][0], plan)
            self.assertEqual(
                assess_receipt(suite, r, "source", plan["bundle_sha256"])["status"],
                "FAIL",
            )

    def test_native_completion_and_preservation(self):
        self.assertFalse(terminal('{"type":"result","is_error":true}', "claude"))
        self.assertTrue(terminal('{"type":"turn.completed"}', "codex"))
        self.assertFalse(
            terminal('{"type":"turn.failed"}\n{"type":"turn.completed"}', "codex")
        )
        before = {
            "workspace": {"fixed": ["file", "a"], "out/value": ["file", "a"]},
            "bundled": {},
        }
        after = copy.deepcopy(before)
        after["workspace"]["out/value"] = ["file", "b"]
        self.assertTrue(preservation(before, after, ["out"]))
        after["workspace"]["fixed"] = ["file", "b"]
        self.assertFalse(preservation(before, after, ["out"]))

    def test_observer_bounds_actual_child_output_and_deadline(self):
        r = observe([os.sys.executable, "-c", "print('x'*100000)"], timeout=2, cap=100)
        self.assertTrue(r["interrupted"])
        self.assertEqual(len(r["stdout"]) + len(r["stderr"]), 100)
        r = observe(
            [os.sys.executable, "-c", "import time;time.sleep(10)"],
            timeout=0.1,
            cap=100,
        )
        self.assertTrue(r["interrupted"])
        self.assertLess(r["seconds"], 3)


class RequestPolicy(unittest.TestCase):
    def test_rejects_media_and_stored_input(self):
        media = [
            {"type": "input_image", "image_url": "https://asset.example/image.png"},
            {"type": "input_file", "file_id": "file-fixture"},
            {"type": "input_audio", "data": "fixture"},
        ]
        bodies = [{"input": [{"role": "user", "content": [block]}]} for block in media]
        bodies += [
            {"input": [{"type": "item_reference", "id": "stored-fixture"}]},
            {"prompt": {"id": "stored-prompt"}},
            {"input": [{"type": "function_call_output", "output": [media[0]]}]},
            {"input": [{"type": "custom_tool_call_output", "output": [media[1]]}]},
            {"input": [{"type": "reasoning", "content": [media[0]]}]},
        ]
        for body in bodies:
            with self.subTest(body=body), self.assertRaises(ValueError):
                prepare_request(
                    config(),
                    "/v1/responses",
                    json.dumps(dict(model="fixture-model", **body)).encode(),
                )
        for block in [
            {
                "type": "image",
                "source": {"type": "url", "url": "https://asset.example/image.png"},
            },
            {
                "type": "document",
                "source": {"type": "url", "url": "https://asset.example/file.pdf"},
            },
            {
                "type": "tool_result",
                "content": [
                    {"type": "image", "source": {"type": "base64", "data": "fixture"}}
                ],
            },
            {
                "type": "tool_result",
                "content": [{"type": "tool_reference", "tool_name": "remote"}],
            },
            {"type": "server_tool_use", "name": "web_search", "input": {}},
        ]:
            for route in ("/v1/messages", "/v1/messages/count_tokens"):
                with (
                    self.subTest(block=block, route=route),
                    self.assertRaises(ValueError),
                ):
                    prepare_request(
                        config("claude"),
                        route,
                        json.dumps(
                            {
                                "model": "fixture-model",
                                "messages": [{"role": "user", "content": [block]}],
                            }
                        ).encode(),
                    )

    def test_preserves_text_reasoning_and_client_tool_continuations(self):
        arguments = {"type": "image", "source": {"url": "https://business.example"}}
        inputs = [
            {
                "role": "user",
                "content": [{"type": "input_text", "text": "Read the fixture"}],
            },
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Reading"}],
            },
            {
                "type": "reasoning",
                "encrypted_content": "opaque",
                "summary": [{"type": "summary_text", "text": "Read first"}],
                "content": [{"type": "reasoning_text", "text": "fixture"}],
            },
            {
                "type": "function_call",
                "call_id": "call-fixture",
                "name": "inspect",
                "arguments": json.dumps(arguments),
            },
            {
                "type": "function_call_output",
                "call_id": "call-fixture",
                "output": [{"type": "input_text", "text": "fixture"}],
            },
            {
                "type": "custom_tool_call",
                "call_id": "custom-fixture",
                "name": "inspect",
                "input": json.dumps(arguments),
            },
            {
                "type": "custom_tool_call_output",
                "call_id": "custom-fixture",
                "output": "fixture",
            },
        ]
        _, raw, _ = prepare_request(
            config(),
            "/v1/responses",
            json.dumps({"model": "fixture-model", "input": inputs}).encode(),
        )
        self.assertEqual(json.loads(raw)["input"], inputs)
        messages = [
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "thinking",
                        "thinking": "Read first",
                        "signature": "opaque",
                    },
                    {"type": "redacted_thinking", "data": "opaque"},
                    {
                        "type": "tool_use",
                        "id": "fixture",
                        "name": "inspect",
                        "input": arguments,
                    },
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "fixture",
                        "content": [{"type": "text", "text": "fixture"}],
                    }
                ],
            },
        ]
        for route in ("/v1/messages", "/v1/messages/count_tokens"):
            _, raw, _ = prepare_request(
                config("claude"),
                route,
                json.dumps(
                    {
                        "model": "fixture-model",
                        "system": [
                            {
                                "type": "text",
                                "text": "Synthetic test",
                                "cache_control": {"type": "ephemeral"},
                            }
                        ],
                        "messages": messages,
                    }
                ).encode(),
            )
            self.assertEqual(json.loads(raw)["messages"], messages)

    def test_output_cap_and_protocol_specific_reasoning(self):
        c = config()
        c["provider_options"] = {"reasoning_effort": "medium"}
        for requested, expected in [(20, 20), (9000, 512)]:
            suffix, raw, cap = prepare_request(
                c,
                "/v1/responses",
                json.dumps(
                    {"model": c["model"], "max_output_tokens": requested}
                ).encode(),
            )
            b = json.loads(raw)
            self.assertEqual((suffix, cap), ("/responses", expected))
            self.assertEqual(b["reasoning"], {"effort": "medium"})
            self.assertFalse(b["store"])
        c = config("claude")
        c["provider_options"] = {"thinking": {"type": "adaptive"}}
        _, raw, cap = prepare_request(
            c, "/v1/messages?beta=true", b'{"model":"fixture-model","max_tokens":100}'
        )
        self.assertEqual(cap, 100)
        self.assertEqual(json.loads(raw)["thinking"], {"type": "adaptive"})

    def test_forbidden_model_routes_and_server_tools(self):
        for route, body in [
            ("https://evil.example/v1/responses", {"model": "fixture-model"}),
            ("/v1/responses?key=secret", {"model": "fixture-model"}),
            ("/v1/responses", {"model": "other"}),
            (
                "/v1/responses",
                {"model": "fixture-model", "tools": [{"type": "web_search"}]},
            ),
            ("/v1/responses", {"model": "fixture-model", "previous_response_id": "id"}),
        ]:
            with self.subTest(route=route, body=body), self.assertRaises(ValueError):
                prepare_request(config(), route, json.dumps(body).encode())
        with self.assertRaises(ValueError):
            prepare_request(
                config(), "/v1/responses", b'{"model":"fixture-model","model":"other"}'
            )

    def test_budget_survives_restart_and_configuration_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = config()
            c["limits"]["requests"] = 1
            Ledger(tmp, c).update(request_bytes=12)
            with self.assertRaises(ValueError):
                Ledger(tmp, c).update(request_bytes=12)
            c["model"] = "changed"
            with self.assertRaises(ValueError):
                Ledger(tmp, c).update()


class Streaming(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.received = []
        self.continue_stream = threading.Event()
        outer = self

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.received.append((self.path, dict(self.headers), json.loads(body)))
                if self.path.startswith("/json"):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        b'{\n  "input_tokens": 12, "usage": {"input_tokens": 12}\n}\n'
                    )
                    return
                if self.path.startswith("/redirect"):
                    self.send_response(302)
                    self.send_header("Location", "https://elsewhere.example")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    self.wfile.write(b'data: {"type":"response.created"}\n\n')
                    self.wfile.flush()
                    outer.continue_stream.wait(1)
                    if self.path.startswith("/truncated"):
                        return
                    terminal = b'data: {"type":"response.completed","response":{"model":"fixture-model","usage":{"input_tokens":7,"output_tokens":2}}}\n\n'
                    for fragment in (terminal[:20], terminal[20:]):
                        self.wfile.write(fragment)
                        self.wfile.flush()
                except OSError:
                    pass

        class LocalServer(ThreadingHTTPServer):
            def server_bind(self):
                TCPServer.server_bind(self)
                self.server_name, self.server_port = self.server_address[:2]

        self.upstream = LocalServer(("127.0.0.1", 0), Upstream)
        self.upstream.daemon_threads = True
        self.up_thread = threading.Thread(
            target=self.upstream.serve_forever, daemon=True
        )
        self.up_thread.start()
        self.c = config()
        self.ledger = Ledger(self.temp.name, self.c)
        self.relay = Relay(
            ("127.0.0.1", 0),
            self.c,
            "fixture-secret",
            self.ledger,
            connection_factory=lambda host, port, **kw: http.client.HTTPConnection(
                "127.0.0.1", self.upstream.server_port, timeout=kw["timeout"]
            ),
        )
        self.thread = threading.Thread(target=self.relay.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.continue_stream.set()
        self.relay.shutdown()
        self.upstream.shutdown()
        self.relay.server_close()
        self.upstream.server_close()
        self.thread.join()
        self.up_thread.join()
        self.temp.cleanup()

    def request(self, *, model="fixture-model", path="/v1/responses"):
        c = http.client.HTTPConnection("127.0.0.1", self.relay.server_port, timeout=3)
        c.request(
            "POST",
            path,
            json.dumps({"model": model, "stream": True}),
            {"Authorization": "Bearer client-not-upstream", "x-api-key": "client-key"},
        )
        return c, c.getresponse()

    def test_incremental_stream_auth_replacement_and_usage(self):
        c, r = self.request()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.readline(), b'data: {"type":"response.created"}\n')
        self.assertFalse(
            self.continue_stream.is_set()
        )  # First event precedes upstream completion.
        self.continue_stream.set()
        r.read()
        c.close()
        for _ in range(20):
            state = self.ledger.update()
            if state["observations"]:
                break
            time.sleep(0.01)
        self.assertEqual(
            state["observations"][0]["usage"], {"input_tokens": 7, "output_tokens": 2}
        )
        headers = {k.lower(): v for k, v in self.received[0][1].items()}
        self.assertEqual(headers["authorization"], "Bearer fixture-secret")
        self.assertNotIn("x-api-key", headers)
        self.assertNotIn("fixture-secret", json.dumps(state))

    def test_body_deadline_closes_client_before_any_forward(self):
        self.relay.config["limits"]["request_seconds"] = 1
        self.relay.config["limits"]["idle_seconds"] = 2
        body = json.dumps({"model": "fixture-model"}).encode()
        with socket.create_connection(
            ("127.0.0.1", self.relay.server_port), timeout=3
        ) as client:
            client.sendall(
                (
                    "POST /v1/responses HTTP/1.1\r\nHost: relay\r\nContent-Length: "
                    + str(len(body))
                    + "\r\n\r\n"
                ).encode()
            )
            start = time.monotonic()
            for byte in body:
                try:
                    client.sendall(bytes([byte]))
                except OSError:
                    break
                time.sleep(0.12)
                if time.monotonic() - start > 1.5:
                    break
        self.assertEqual(self.received, [])
        self.assertEqual(self.ledger.update()["requests"], 0)

    def test_model_rejection_does_not_reach_provider(self):
        c, r = self.request(model="other")
        self.assertEqual(r.status, 400)
        r.read()
        c.close()
        self.assertEqual(self.received, [])

    def test_pretty_json_response_is_not_sse_framed(self):
        self.relay.config["api_base_url"] = "https://provider.example/json"
        c, r = self.request()
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(r.read())["input_tokens"], 12)
        c.close()
        for _ in range(20):
            state = self.ledger.update()
            if state["observations"]:
                break
            time.sleep(0.01)
        self.assertEqual(state["observations"][0]["status"], "complete")
        self.assertEqual(state["observations"][0]["usage"], {"input_tokens": 12})

    def test_truncated_stream_and_output_limit_remain_incomplete(self):
        for base, limit in [
            ("https://provider.example/truncated", 65536),
            ("https://provider.example/v1", 8),
        ]:
            self.relay.config["api_base_url"] = base
            self.relay.config["limits"]["response_bytes"] = limit
            self.continue_stream.set()
            c, r = self.request()
            r.read()
            c.close()
        for _ in range(30):
            state = self.ledger.update()
            if len(state["observations"]) == 2:
                break
            time.sleep(0.01)
        self.assertEqual(
            [o["status"] for o in state["observations"]], ["incomplete"] * 2
        )
        self.assertEqual(state["requests"], 2)

    def test_redirect_is_never_followed(self):
        self.relay.config["api_base_url"] = "https://provider.example/redirect"
        # Ledger identity is fixed independently from the test's upstream routing.
        c, r = self.request()
        self.assertEqual(r.status, 502)
        self.assertEqual(r.read(), b"")
        c.close()
        self.assertEqual(len(self.received), 1)


if __name__ == "__main__":
    unittest.main()


class AdditionalBoundaries(unittest.TestCase):
    def test_agent_cannot_supply_verifier(self):
        for argv in [
            ["python3", "/work/verify.py"],
            ["python3", "-m", "verify"],
            ["python3", "/oracle/verify.py"],
            ["/work/verify.py"],
        ]:
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                validate_scenarios([dict(scenario(), verifier=argv)])

    def test_writable_roots_are_directories(self):
        with self.assertRaisesRegex(ValueError, "directories"):
            validate_scenarios([dict(scenario(), writable_paths=["skill/SKILL.md"])])

    def test_namespace_client_tools_and_nested_server_tool_rejection(self):
        body = {
            "model": "fixture-model",
            "tools": [
                {
                    "type": "namespace",
                    "name": "functions",
                    "tools": [{"type": "function", "name": "shell", "parameters": {}}],
                }
            ],
        }
        prepare_request(config(), "/v1/responses", json.dumps(body).encode())
        body["tools"][0]["tools"][0]["type"] = "web_search"
        with self.assertRaises(ValueError):
            prepare_request(config(), "/v1/responses", json.dumps(body).encode())

    def test_plan_only_never_reads_token_or_launches(self):
        import native_harness
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "container-tests.json").write_text(json.dumps(profile()))
            with (
                patch.object(os, "environ", {}),
                patch.object(native_harness.subprocess, "Popen") as launch,
                patch.object(
                    os.sys,
                    "argv",
                    [
                        "native_harness.py",
                        str(root),
                        "--harness",
                        "codex",
                        "--plan-only",
                    ],
                ),
                patch("builtins.print"),
            ):
                self.assertEqual(native_harness.main(), 0)
                launch.assert_not_called()

    def test_hook_mounts_absent_from_preparation_and_evidence_retained(self):
        from native_harness import run_scenario, Runtime

        class FakeRuntime:
            mount = staticmethod(Runtime.mount)

            def __init__(self, output):
                self.output, self.config, self.internal = output, config(), "internal"
                self.jobs = []

            def volume(self, suffix):
                return suffix

            def job(self, suffix, mounts, argv, **kwargs):
                stage = argv[-1]
                self.jobs.append((stage, mounts))
                if stage == "snapshot":
                    stdout = json.dumps({"workspace": {}, "bundled": {}})
                elif stage == "run":
                    stdout = '{"type":"turn.completed"}'
                elif stage == "verify":
                    stdout = "invalid verifier data"
                else:
                    stdout = ""
                return dict(
                    stdout=stdout,
                    stderr="diagnostic-marker",
                    exit_code=0,
                    interrupted=False,
                    seconds=0.01,
                )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bundle/skill").mkdir(parents=True)
            for name in ["prompt.txt", "skill/SKILL.md", "verify.py", "hooks.json"]:
                (root / "bundle" / name).write_text("fixture")
            (root / "bundle/hooks.json").chmod(0o600)
            runtime = FakeRuntime(root)
            s = dict(scenario(), hooks="hooks.json")
            old = os.umask(0o077)
            try:
                result = run_scenario(runtime, s, 0)
            finally:
                os.umask(old)
            self.assertEqual(result["state"], "INCOMPLETE")
            for stage, mounts in runtime.jobs:
                has_hooks = any("/etc/codex/hooks.json" in value for value in mounts)
                self.assertEqual(has_hooks, stage == "run")
            self.assertIn(
                "diagnostic-marker", (root / "scenario-0/verifier.json").read_text()
            )
            self.assertTrue((root / "scenario-0/before.json").exists())
            self.assertEqual((root / "scenario-0/config").stat().st_mode & 0o777, 0o755)
            self.assertEqual(
                (root / "scenario-0/config/prompt.txt").stat().st_mode & 0o777, 0o444
            )


class ExampleOracle(unittest.TestCase):
    def test_read_proof_rejects_echo_compound_and_wrong_tool(self):
        import importlib.util

        path = (
            Path(__file__).resolve().parent.parent
            / "assets/native-example/oracle/verify.py"
        )
        spec = importlib.util.spec_from_file_location("fixture_oracle", path)
        oracle = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(oracle)
        installed = "/home/agent/.agents/skills/fixture-skill/SKILL.md"
        self.assertTrue(oracle.read_command("cat " + installed))
        for command in [
            "echo " + installed,
            "cat " + installed + "; echo spoof",
            "cat /work/fixture-skill/SKILL.md",
        ]:
            self.assertFalse(oracle.read_command(command))
        events = [
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "x",
                            "name": "Write",
                            "input": {"command": "cat " + installed},
                        }
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "x",
                            "content": "# Fixture Skill native-skill-loaded",
                        }
                    ]
                },
            },
        ]
        self.assertFalse(oracle.observed_read(events))
        events[0]["message"]["content"][0]["name"] = "Bash"
        self.assertTrue(oracle.observed_read(events))


class OutputOwnership(unittest.TestCase):
    def test_existing_output_is_not_modified_on_rejection(self):
        import native_harness
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            (root / "container-tests.json").write_text(json.dumps(profile()))
            existing = Path(tmp) / "existing"
            existing.mkdir()
            (existing / "sentinel").write_text("preserve")
            for destination in (root, existing):
                before = sorted(p.name for p in destination.iterdir())
                with (
                    patch.object(
                        os.sys,
                        "argv",
                        [
                            "native_harness.py",
                            str(root),
                            "--harness",
                            "codex",
                            "--output",
                            str(destination),
                        ],
                    ),
                    patch("builtins.print"),
                ):
                    self.assertEqual(native_harness.main(), 2)
                self.assertEqual(sorted(p.name for p in destination.iterdir()), before)


class ServerExecutionBoundary(unittest.TestCase):
    def test_server_connectors_and_stateful_context_are_not_forwarded(self):
        for field in ("mcp_servers", "container", "conversation", "web_search_options"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                prepare_request(
                    config(),
                    "/v1/responses",
                    json.dumps({"model": "fixture-model", field: []}).encode(),
                )
