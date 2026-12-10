"""Exercise the native control transport without a real Codex home or daemon."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from plugin_hook_rpc import CodexHookRpc
from plugin_hook_socket import HookSocket, LIMIT
from plugin_native import InstallError


def read_exact(connection, length):
    value = b""
    while len(value) < length:
        chunk = connection.recv(length - len(value))
        if not chunk:
            raise EOFError()
        value += chunk
    return value


def frame(payload, opcode=1, final=True):
    prefix = bytes([(128 if final else 0) | opcode])
    size = len(payload)
    return prefix + (bytes([size]) if size < 126 else
                     b"\x7e" + struct.pack("!H", size) if size < 65536 else
                     b"\x7f" + struct.pack("!Q", size)) + payload


def read_client(connection):
    first, second = read_exact(connection, 2)
    assert first & 128 and second & 128, "client must mask final frames"
    size = second & 127
    if size == 126:
        size = struct.unpack("!H", read_exact(connection, 2))[0]
    elif size == 127:
        size = struct.unpack("!Q", read_exact(connection, 8))[0]
    mask = read_exact(connection, 4)
    data = read_exact(connection, size)
    return first & 15, bytes(b ^ mask[i % 4] for i, b in enumerate(data))


@contextmanager
def daemon(handler, *, bad_handshake=False):
    errors = []
    with tempfile.TemporaryDirectory(prefix="hook-ws-", dir="/tmp") as temporary:
        path = str(Path(temporary) / "control.sock")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(path)
            listener.listen(1)
            listener.settimeout(3)

            def serve():
                try:
                    connection, _ = listener.accept()
                    with connection:
                        connection.settimeout(3)
                        header = b""
                        while not header.endswith(b"\r\n\r\n"):
                            header += read_exact(connection, 1)
                        fields = dict(line.split(": ", 1) for line in header.decode().split("\r\n")[1:-2])
                        accept = base64.b64encode(hashlib.sha1(
                            (fields["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()
                        ).digest()).decode()
                        if bad_handshake:
                            accept = "invalid"
                        connection.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                                            f"Connection: keep-alive, Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n").encode())
                        handler(connection)
                except BaseException as exc:
                    errors.append(exc)

            worker = threading.Thread(target=serve)
            worker.start()
            try:
                yield path
            finally:
                worker.join(4)
                assert not worker.is_alive(), "fixture daemon did not finish"
                if errors:
                    raise errors[0]


class SocketTests(unittest.TestCase):
    def test_ping_fragmentation_masking_and_large_request(self):
        payload = b"x" * 70000

        def serve(connection):
            self.assertEqual(read_client(connection), (1, payload))
            connection.sendall(frame(b'{"value":', final=False) + frame(b"ping", opcode=9)
                               + frame(b'"ok"}', opcode=0))
            self.assertEqual(read_client(connection), (10, b"ping"))

        with daemon(serve) as path:
            client = HookSocket(path, 1)
            try:
                deadline = time.monotonic() + 2
                client.send(payload, deadline)
                self.assertEqual(json.loads(client.receive(deadline)), {"value": "ok"})
            finally:
                client.close()

    def test_invalid_handshake_rejected(self):
        with daemon(lambda connection: None, bad_handshake=True) as path:
            with self.assertRaises(InstallError) as error:
                HookSocket(path, 1)
            self.assertEqual(error.exception.code, "HOOK_PROTOCOL")

    def test_invalid_frames_and_oversized_lengths_are_rejected_before_payload(self):
        cases = [b"\x81\x7f" + struct.pack("!Q", LIMIT + 1), b"\xc1\x00",
                 b"\x81\x80", b"\x80\x00", b"\x09\x00", b"\x82\x00",
                 b"\x81\x7e\x00\x01", b"\x81\x7f" + struct.pack("!Q", 1)]
        for payload in cases:
            with self.subTest(payload=payload):
                with daemon(lambda c: c.sendall(payload)) as path:
                    client = HookSocket(path, 1)
                    try:
                        with self.assertRaises(InstallError) as error:
                            client.receive(time.monotonic() + 1)
                        self.assertEqual(error.exception.code, "HOOK_PROTOCOL")
                    finally:
                        client.close()

    def test_read_has_one_deadline(self):
        client = HookSocket.__new__(HookSocket)
        client.socket, peer = socket.socketpair()
        try:
            started = time.monotonic()
            with self.assertRaises(socket.timeout):
                client.receive(started + 0.05)
            self.assertLess(time.monotonic() - started, 0.5)
        finally:
            client.close()
            peer.close()

    def test_regular_file_and_other_owner_are_refused(self):
        with tempfile.NamedTemporaryFile() as f:
            with self.assertRaises(InstallError):
                HookSocket(f.name, 1)
        with patch("plugin_hook_socket.Path.stat", return_value=SimpleNamespace(st_mode=0o140600, st_uid=os.getuid() + 1)):
            with self.assertRaises(InstallError):
                HookSocket("/unused.sock", 1)


class ActiveDaemonTests(unittest.TestCase):
    def test_rpc_uses_existing_daemon_checks_thread_and_requests_reload(self):
        calls = []

        def serve(connection):
            while True:
                try:
                    _, payload = read_client(connection)
                except EOFError:
                    return
                request = json.loads(payload)
                calls.append(request)
                if "id" not in request:
                    continue
                result = {"data": [{"hooks": [], "errors": [], "warnings": []}]} if request["method"] == "hooks/list" else {}
                connection.sendall(frame(json.dumps({"id": request["id"], "result": result}).encode()))

        with daemon(serve) as path:
            runner = Mock(return_value=SimpleNamespace(returncode=0, stdout=json.dumps({"status": "running", "socketPath": path})))
            launcher = Mock(side_effect=AssertionError("must not start a separate server"))
            with CodexHookRpc(SimpleNamespace(env={"CODEX_THREAD_ID": "task"}), Path.cwd(), runner=runner, popen=launcher) as rpc:
                self.assertEqual(rpc.runtime, "active_daemon")
                rpc.request("config/batchWrite", {"reloadUserConfig": True})
            self.assertEqual(calls[2]["params"], {"threadId": "task"})
            self.assertEqual(calls[3]["method"], "config/batchWrite")
            launcher.assert_not_called()

    def test_active_task_daemon_failure_never_falls_back(self):
        launcher = Mock()
        with self.assertRaises(InstallError) as error:
            with CodexHookRpc(SimpleNamespace(env={"CODEX_THREAD_ID": "task"}), Path.cwd(),
                              runner=Mock(return_value=SimpleNamespace(returncode=1)), popen=launcher):
                pass
        self.assertEqual(error.exception.code, "HOOK_DAEMON_UNAVAILABLE")
        launcher.assert_not_called()

    def test_rejected_native_response_has_no_retry_or_raw_error(self):
        count = []

        def serve(connection):
            _, payload = read_client(connection)
            request = json.loads(payload)
            count.append(request)
            connection.sendall(frame(json.dumps({"id": request["id"], "error": {"message": "private detail"}}).encode()))

        with daemon(serve) as path:
            runner = Mock(return_value=SimpleNamespace(returncode=0, stdout=json.dumps({"status": "running", "socketPath": path})))
            with self.assertRaises(InstallError) as error:
                with CodexHookRpc(SimpleNamespace(env={}), Path.cwd(), runner=runner):
                    pass
            self.assertEqual(error.exception.code, "HOOK_NATIVE_REJECTED")
            self.assertNotIn("private detail", str(error.exception))
            self.assertEqual(len(count), 1)


if __name__ == "__main__":
    unittest.main()
