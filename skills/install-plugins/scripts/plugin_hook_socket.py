"""Bounded RFC 6455 client for the native local Codex control socket."""
from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
import socket
import stat
import struct
import time

from plugin_native import InstallError


LIMIT = 8 * 1024 * 1024


class HookSocket:
    """Only connects to the Unix socket advertised by the selected native CLI."""

    def __init__(self, path, timeout):
        self.socket = None
        if not hasattr(socket, "AF_UNIX") or not hasattr(os, "getuid"):
            raise InstallError("HOOK_DAEMON_UNAVAILABLE", "Native Unix control sockets are unavailable on this host")
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise InstallError("HOOK_DAEMON_IDENTITY", "Native daemon socket identity is unavailable")
        info = Path(path).stat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
            raise InstallError("HOOK_DAEMON_IDENTITY", "Native daemon socket is not owned by this user")
        parent = Path(path).resolve(strict=True).parent.stat()
        if parent.st_uid != os.getuid() or parent.st_mode & 0o022:
            raise InstallError("HOOK_DAEMON_IDENTITY", "Native daemon socket directory is not private to this user")
        try:
            self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            deadline = time.monotonic() + timeout
            self.remaining(deadline)
            self.socket.connect(path)
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            request = ("GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
                       "Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                       f"Sec-WebSocket-Key: {key}\r\n\r\n").encode("ascii")
            self.write(request, deadline)
            header = bytearray()
            while not header.endswith(b"\r\n\r\n"):
                if len(header) >= 16384:
                    raise InstallError("HOOK_PROTOCOL", "Native handshake exceeds its bound")
                header.extend(self.read(1, deadline))
            lines = header.decode("ascii").split("\r\n")
            headers = {}
            for line in lines[1:-2]:
                name, value = line.split(":", 1)
                name = name.strip().lower()
                if name in headers:
                    raise ValueError("duplicate header")
                headers[name] = value.strip()
            accept = base64.b64encode(hashlib.sha1(
                (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")
            ).digest()).decode("ascii")  # RFC 6455 handshake, not a trust hash.
            if (lines[0] != "HTTP/1.1 101 Switching Protocols"
                    or headers.get("upgrade", "").lower() != "websocket"
                    or "upgrade" not in [v.strip() for v in headers.get("connection", "").lower().split(",")]
                    or headers.get("sec-websocket-accept") != accept
                    or "sec-websocket-extensions" in headers
                    or "sec-websocket-protocol" in headers):
                raise InstallError("HOOK_PROTOCOL", "Native WebSocket handshake was rejected")
        except BaseException:
            self.close()
            raise

    def remaining(self, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise InstallError("HOOK_TIMEOUT", "Native hook operation timed out; inspect state before retrying")
        self.socket.settimeout(remaining)

    def read(self, size, deadline):
        value = bytearray()
        while len(value) < size:
            self.remaining(deadline)
            chunk = self.socket.recv(min(size - len(value), 65536))
            if not chunk:
                raise InstallError("HOOK_TRANSPORT", "Native hook connection closed")
            value.extend(chunk)
        return bytes(value)

    def write(self, data, deadline):
        offset = 0
        while offset < len(data):
            self.remaining(deadline)
            count = self.socket.send(data[offset:offset + 65536])
            if not count:
                raise InstallError("HOOK_TRANSPORT", "Native hook connection closed")
            offset += count

    def send(self, payload, deadline, opcode=1):
        if len(payload) > LIMIT:
            raise InstallError("HOOK_PROTOCOL", "Native hook request exceeds its bound")
        size = len(payload)
        header = bytes([0x80 | opcode])
        header += (bytes([0x80 | size]) if size < 126 else
                   bytes([0x80 | 126]) + struct.pack("!H", size) if size < 65536 else
                   bytes([0x80 | 127]) + struct.pack("!Q", size))
        mask = os.urandom(4)
        encoded = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        self.write(header + mask + encoded, deadline)

    def receive(self, deadline):
        message, fragmented, frames = bytearray(), False, 0
        while True:
            frames += 1
            if frames > 1024:
                raise InstallError("HOOK_PROTOCOL", "Native hook frame count exceeds its bound")
            first, second = self.read(2, deadline)
            final, opcode, size = bool(first & 0x80), first & 15, second & 127
            if first & 0x70 or second & 0x80:
                raise InstallError("HOOK_PROTOCOL", "Invalid native hook frame")
            if size == 126:
                size = struct.unpack("!H", self.read(2, deadline))[0]
                if size < 126:
                    raise InstallError("HOOK_PROTOCOL", "Invalid native hook frame length")
            elif size == 127:
                size = struct.unpack("!Q", self.read(8, deadline))[0]
                if size < 65536:
                    raise InstallError("HOOK_PROTOCOL", "Invalid native hook frame length")
            if size > LIMIT or len(message) + size > LIMIT:
                raise InstallError("HOOK_PROTOCOL", "Native hook response exceeds its bound")
            if opcode >= 8 and (not final or size > 125):
                raise InstallError("HOOK_PROTOCOL", "Invalid native hook control frame")
            payload = self.read(size, deadline)
            if opcode == 8:
                raise InstallError("HOOK_TRANSPORT", "Native hook connection closed")
            if opcode == 9:
                self.send(payload, deadline, opcode=10)
                continue
            if opcode == 10:
                continue
            if (opcode == 1 and fragmented) or (opcode == 0 and not fragmented) or opcode not in {0, 1}:
                raise InstallError("HOOK_PROTOCOL", "Invalid native hook message sequence")
            message.extend(payload)
            if final:
                return bytes(message)
            fragmented = True

    def close(self):
        if self.socket:
            self.socket.close()
            self.socket = None
