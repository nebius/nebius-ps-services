"""Fixed-upstream HTTP/SSE relay. Run in its own container, never in the agent."""

import argparse
import fcntl
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
from socketserver import TCPServer
import ssl
import threading
import time
from urllib.parse import urlsplit

from tsc_support.contracts import fingerprint, read_json, require
from tsc_support.native_contract import validate_native


def json_body(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "duplicate request key")
            result[key] = value
        return result

    def invalid(_):
        raise ValueError("non-finite request value")

    value = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)
    require(isinstance(value, dict), "request must be an object")
    return value


class Ledger:
    """Reserve before forwarding; a failed request never refunds its reservation."""

    def __init__(self, directory, config):
        self.directory = Path(directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.config = config
        self.identity = fingerprint(config)
        self.thread_lock = threading.Lock()

    def update(self, *, request_bytes=None, observation=None):
        with self.thread_lock, (self.directory / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            path = self.directory / "ledger.json"
            state = (
                read_json(path)
                if path.exists()
                else {
                    "config_sha256": self.identity,
                    "requests": 0,
                    "request_bytes": 0,
                    "observations": [],
                }
            )
            require(
                state["config_sha256"] == self.identity, "ledger configuration changed"
            )
            require(
                type(state["requests"]) is int
                and state["requests"] >= 0
                and type(state["request_bytes"]) is int
                and state["request_bytes"] >= 0,
                "invalid existing ledger",
            )
            if request_bytes is not None:
                limits = self.config["limits"]
                require(
                    state["requests"] < limits["requests"], "request budget exhausted"
                )
                require(
                    state["request_bytes"] + request_bytes
                    <= limits["total_request_bytes"],
                    "request byte budget exhausted",
                )
                state["requests"] += 1
                state["request_bytes"] += request_bytes
            if observation is not None:
                require(
                    len(state["observations"]) < self.config["limits"]["requests"],
                    "observation limit exceeded",
                )
                state["observations"].append(observation)
            temporary = self.directory / "ledger.tmp"
            fd = os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w") as stream:
                json.dump(state, stream, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            return state


def text_content(value, types):
    """Validate protocol content blocks, never arbitrary client-tool arguments."""
    if isinstance(value, str):
        return
    require(isinstance(value, list), "expected text content")
    for block in value:
        require(isinstance(block, dict), "invalid content block")
        kind = block.get("type")
        require(
            isinstance(kind, str) and kind in types, "only text content is supported"
        )
        field = "refusal" if kind == "refusal" else "text"
        require(isinstance(block.get(field), str), "invalid text content")


def responses_input(value):
    if isinstance(value, str):
        return
    require(isinstance(value, list), "invalid Responses input")
    for item in value:
        require(isinstance(item, dict), "invalid Responses item")
        kind = item.get("type", "message")
        if kind == "message":
            text_content(item.get("content"), {"input_text", "output_text", "refusal"})
        elif kind == "reasoning":
            # Keep native opaque reasoning continuation unchanged.
            text_content(item.get("summary", []), {"summary_text"})
            text_content(item.get("content", []), {"reasoning_text"})
        elif kind in ("function_call_output", "custom_tool_call_output"):
            text_content(item.get("output"), {"input_text"})
        else:
            require(
                kind in ("function_call", "custom_tool_call"),
                "unsupported Responses item or stored-item reference",
            )


def messages_input(body):
    if "system" in body:
        text_content(body["system"], {"text"})
    messages = body.get("messages", [])
    require(isinstance(messages, list), "invalid Messages input")
    for message in messages:
        require(isinstance(message, dict), "invalid message")
        content = message.get("content")
        if isinstance(content, str):
            continue
        require(isinstance(content, list), "invalid message content")
        for block in content:
            require(isinstance(block, dict), "invalid message block")
            kind = block.get("type")
            if kind == "text":
                text_content([block], {"text"})
            elif kind == "tool_result":
                text_content(block.get("content", ""), {"text"})
            else:
                # Tool input is application JSON, not provider content. Thinking
                # and redacted thinking must round-trip without modification.
                require(
                    kind in ("tool_use", "thinking", "redacted_thinking"),
                    "unsupported Messages content or server-tool reference",
                )


def prepare_request(config, path, raw):
    """Only text/client-tool protocol routes; no arbitrary proxy or server tools."""
    parsed = urlsplit(path)
    require(
        not parsed.scheme and not parsed.netloc and not parsed.fragment, "invalid route"
    )
    responses = config["harness"] == "codex"
    routes = (
        {"/v1/responses": "/responses"}
        if responses
        else {
            "/v1/messages": "/v1/messages",
            "/v1/messages/count_tokens": "/v1/messages/count_tokens",
        }
    )
    require(
        parsed.path in routes and parsed.query in ("", "beta=true"), "unsupported route"
    )
    require(len(raw) <= config["limits"]["request_bytes"], "request too large")
    body = json_body(raw)
    require(body.get("model") == config["model"], "undeclared model")
    require(
        not any(
            k in body
            for k in (
                "background",
                "previous_response_id",
                "conversation",
                "prompt",
                "mcp_servers",
                "container",
                "web_search_options",
            )
        ),
        "stateful, background or server-side provider execution is unsupported",
    )
    if responses:
        responses_input(body.get("input", []))
    else:
        messages_input(body)
    tools = body.get("tools", [])
    require(isinstance(tools, list), "invalid tools")

    def validate_tools(items, depth=0):
        require(
            isinstance(items, list) and len(items) <= 256 and depth <= 4,
            "invalid client tool collection",
        )
        for tool in items:
            require(isinstance(tool, dict), "invalid tool")
            if responses and tool.get("type") == "namespace":
                validate_tools(tool.get("tools"), depth + 1)
            else:
                require(
                    tool.get("type")
                    in ({"function", "custom"} if responses else {None, "custom"}),
                    "server-side tools are unsupported",
                )

    validate_tools(tools)
    field = "max_output_tokens" if responses else "max_tokens"
    counting = parsed.path.endswith("/count_tokens")
    requested = body.get(field, config["model_max_output_tokens"])
    require(type(requested) is int and requested > 0, "invalid output limit")
    if not counting:
        body[field] = min(requested, config["model_max_output_tokens"])
    options = config.get("provider_options", {})
    if responses:
        body["store"] = False
        if "reasoning_effort" in options:
            body["reasoning"] = {"effort": options["reasoning_effort"]}
    else:
        for key, value in options.items():
            if not counting:
                body[key] = value
    encoded = json.dumps(body, separators=(",", ":"), allow_nan=False).encode()
    require(
        len(encoded) <= config["limits"]["request_bytes"],
        "transformed request too large",
    )
    suffix = routes[parsed.path] + ("?" + parsed.query if parsed.query else "")
    return suffix, encoded, None if counting else body[field]


class Usage:
    """Only bounded numeric usage and exact model-match observations leave the stream."""

    def __init__(self, model):
        self.model = model
        self.pending = b""
        self.values = {}
        self.model_match = None
        self.terminal = None

    def accept(self, value):
        if not isinstance(value, dict):
            return
        if isinstance(value.get("model"), str):
            same = value["model"] == self.model
            self.model_match = (
                same if self.model_match is None else self.model_match and same
            )
        usage = value.get("usage", {})
        if isinstance(usage, dict):
            for key in (
                "input_tokens",
                "output_tokens",
                "total_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
            ):
                v = usage.get(key)
                if type(v) is int and 0 <= v < 2**63:
                    self.values[key] = v
        if value.get("type") in {
            "response.completed",
            "response.incomplete",
            "response.failed",
            "message_stop",
            "error",
        }:
            self.terminal = value["type"]
        for key in ("response", "message"):
            self.accept(value.get(key))

    def feed(self, chunk):
        self.pending += chunk
        while b"\n" in self.pending:
            line, self.pending = self.pending.split(b"\n", 1)
            if line.startswith(b"data:"):
                try:
                    self.accept(json.loads(line[5:].strip()))
                except (ValueError, UnicodeError):
                    pass


class Relay(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self):
        # No reverse DNS dependency for this private local listener.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def __init__(self, address, config, credential, ledger, *, connection_factory=None):
        self.config, self.credential, self.ledger = config, credential, ledger
        self.connection_factory = connection_factory or http.client.HTTPSConnection
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(self.server.config["limits"]["idle_seconds"])

    def fail(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def do_GET(self):
        self.fail(405)

    def do_POST(self):
        config = self.server.config
        conn = None
        reserved = False
        started = time.monotonic()
        observation = {"status": "rejected", "response_bytes": 0, "usage": {}}
        headers_sent = False
        deadline = started + config["limits"]["request_seconds"]
        expired = threading.Event()

        def cancel():
            expired.set()
            sockets = [self.connection]
            if conn and conn.sock:
                sockets.append(conn.sock)
            for sock in sockets:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            if conn:
                conn.close()

        timer = threading.Timer(config["limits"]["request_seconds"], cancel)
        timer.daemon = True
        timer.start()
        try:
            require(
                not self.headers.get("Transfer-Encoding"),
                "chunked requests unsupported",
            )
            lengths = self.headers.get_all("Content-Length", [])
            require(len(lengths) == 1 and lengths[0].isdigit(), "invalid length")
            length = int(lengths[0])
            require(0 < length <= config["limits"]["request_bytes"], "invalid size")
            raw = self.rfile.read(length)
            require(len(raw) == length, "truncated request")
            suffix, encoded, cap = prepare_request(config, self.path, raw)
            require(
                not expired.is_set() and time.monotonic() < deadline, "request deadline"
            )
            self.server.ledger.update(request_bytes=len(encoded))
            reserved = True
            observation["effective_output_cap"] = cap
            url = urlsplit(config["api_base_url"])
            conn = self.server.connection_factory(
                url.hostname,
                url.port or 443,
                timeout=config["limits"]["idle_seconds"],
                context=ssl.create_default_context(),
            )
            headers = {
                "Content-Type": "application/json",
                "Accept": "text/event-stream, application/json",
            }
            # Never forward caller authorization, Host, routing or proxy headers.
            for key in ("anthropic-version", "anthropic-beta"):
                if self.headers.get(key):
                    require(len(self.headers[key]) <= 4096, "header too large")
                    headers[key] = self.headers[key]
            auth = config["api_auth"]
            if auth != "none":
                headers["Authorization" if auth == "bearer" else auth] = (
                    "Bearer " if auth == "bearer" else ""
                ) + self.server.credential
            try:
                require(
                    not expired.is_set() and time.monotonic() < deadline,
                    "request deadline",
                )
                conn.connect()
                require(
                    not expired.is_set() and time.monotonic() < deadline,
                    "request deadline",
                )
                conn.request("POST", url.path + suffix, body=encoded, headers=headers)
                response = conn.getresponse()
                observation["http_status"] = response.status
                require(200 <= response.status < 300, "upstream rejected request")
                content = response.getheader("Content-Type", "").split(";")[0]
                require(
                    content in {"text/event-stream", "application/json"},
                    "unsupported response",
                )
                self.send_response(response.status)
                self.send_header("Content-Type", content)
                self.send_header("Connection", "close")
                self.end_headers()
                headers_sent = True
                usage = Usage(config["model"])
                json_chunks = bytearray()
                while True:
                    require(time.monotonic() < deadline, "request deadline")
                    chunk = response.read1(8192)
                    if not chunk:
                        break
                    observation["response_bytes"] += len(chunk)
                    require(
                        observation["response_bytes"]
                        <= config["limits"]["response_bytes"],
                        "response limit",
                    )
                    if content == "text/event-stream":
                        usage.feed(chunk)
                    else:
                        json_chunks.extend(chunk)
                    self.wfile.write(chunk)
                    self.wfile.flush()
                if content == "application/json":
                    try:
                        usage.accept(json.loads(json_chunks))
                    except ValueError:
                        raise ValueError("invalid upstream JSON") from None
                observation.update(
                    status="complete",
                    usage=usage.values,
                    model_match=usage.model_match,
                    terminal=usage.terminal,
                )
                if content == "text/event-stream" and usage.terminal not in {
                    "response.completed",
                    "message_stop",
                }:
                    observation["status"] = "incomplete"
            finally:
                timer.cancel()
        except (
            ValueError,
            OSError,
            http.client.HTTPException,
            UnicodeError,
            RecursionError,
        ):
            observation["status"] = "incomplete" if reserved else "rejected"
            if not headers_sent:
                try:
                    self.fail(502 if reserved else 400)
                except OSError:
                    pass
        finally:
            timer.cancel()
            self.close_connection = True
            if conn:
                conn.close()
            if reserved:
                observation["seconds"] = round(time.monotonic() - started, 6)
                self.server.ledger.update(observation=observation)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", required=True)
    p.add_argument("--secret", required=True)
    p.add_argument("--ledger", required=True)
    args = p.parse_args()
    config = validate_native(read_json(args.config))
    credential = Path(args.secret).read_text().strip()
    require(config["api_auth"] == "none" or bool(credential), "credential unavailable")
    require(not any(c in credential for c in "\r\n\x00"), "invalid credential")
    ledger = Ledger(args.ledger, config)
    ledger.update()  # Fail before serving if an existing ledger changed or is corrupt.
    Relay(("0.0.0.0", 8080), config, credential, ledger).serve_forever()


if __name__ == "__main__":
    main()
