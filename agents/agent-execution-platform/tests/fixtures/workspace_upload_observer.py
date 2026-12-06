"""Bounded provider-side S3 observer for the owned local upload trial only.

The pinned mc JSON protocol is inspected at its exact source revision. Raw trace
records never leave this parser: retain only API names, status codes and hashed
paths. Private fixture credentials reside solely in a protected mounted config.
"""

import hashlib
import json
import os
import secrets
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit


class ObjectTrace:
    def __init__(self, binding, scanner_binding, image_id):
        self.binding, self.image_id = binding, image_id
        self.command = [scanner_binding["docker_binary"], "--host", scanner_binding["endpoint"]]
        self.temporary = tempfile.TemporaryDirectory(prefix="aep-upload-trace-")
        self.directory = Path(self.temporary.name)
        self.directory.chmod(0o700)
        self.environment = {"PATH": os.defpath, "DOCKER_CONFIG": str(self.directory / "docker")}
        (self.directory / "docker").mkdir(mode=0o700)
        self.owner = "upload-trace-" + secrets.token_hex(12)
        self.child = self.reader = None
        self.events, self.error = [], None
        self.condition = threading.Condition()
        self.stopping = False

    def docker(self, *args):
        result = subprocess.run(
            [*self.command, *args],
            env=self.environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if result.returncode:
            raise AssertionError("Owned trace Docker operation failed")
        return result.stdout

    def start(self):
        port = str(urlsplit(self.binding.endpoint_url).port)
        candidates = self.docker("ps", "-q", "--filter", "label=aep.custody.owner").split()
        selected = []
        for identity in candidates:
            row = json.loads(self.docker("inspect", identity))[0]
            ports = row["NetworkSettings"]["Ports"].get("9000/tcp") or []
            if row["Image"] == self.image_id and any(p["HostPort"] == port for p in ports):
                selected.append(identity)
        if len(selected) != 1:
            raise AssertionError("Owned S3 fixture identity is ambiguous")
        config_dir = self.directory / "mc"
        config_dir.mkdir(mode=0o700)
        config = config_dir / "config.json"
        config.write_text(
            json.dumps(
                {
                    "version": "10",
                    "aliases": {
                        "fixture": {
                            "url": "http://127.0.0.1:9000",
                            "accessKey": self.binding.access_key_id,
                            "secretKey": self.binding.secret_access_key,
                            "api": "S3v4",
                            "path": "auto",
                        }
                    },
                }
            )
        )
        config.chmod(0o600)
        args = [
            "run",
            "--name",
            self.owner,
            "--label",
            "aep.upload.trace.owner=" + self.owner,
            "--pull=never",
            "--network",
            "container:" + selected[0],
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--memory",
            "128m",
            "--memory-swap",
            "128m",
            "--cpus",
            "0.25",
            "--pids-limit",
            "32",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--env",
            "GOMAXPROCS=2",
            "--mount",
            f"type=bind,src={config_dir},dst=/trace-config",
            self.image_id,
            "timeout",
            "120",
            "mc",
            "--config-dir",
            "/trace-config",
            "--json",
            "admin",
            "trace",
            "--call",
            "s3",
            "fixture",
        ]
        self.child = subprocess.Popen(
            [*self.command, *args],
            env=self.environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.reader = threading.Thread(target=self.consume, daemon=True)
        self.reader.start()

    def consume(self):
        buffer, total = "", 0
        decoder = json.JSONDecoder()
        try:
            while chunk := os.read(self.child.stdout.fileno(), 4096):
                total += len(chunk)
                if total > 512 * 1024:
                    raise ValueError
                buffer += chunk.decode("utf-8")
                while buffer.strip():
                    buffer = buffer.lstrip()
                    try:
                        value, end = decoder.raw_decode(buffer)
                    except json.JSONDecodeError:
                        if len(buffer) > 32 * 1024:
                            raise ValueError from None
                        break
                    buffer = buffer[end:]
                    if (
                        value.get("status") != "success"
                        or value.get("type") != "S3"
                        or not isinstance(value.get("api"), str)
                        or type(value.get("statusCode")) is not int
                    ):
                        self.error = "Provider trace schema differs from the pinned S3 format"
                        raise ValueError
                    safe = {
                        "api": value["api"],
                        "status": value["statusCode"],
                        "path_digest": hashlib.sha256(value.get("path", "").encode()).hexdigest(),
                    }
                    with self.condition:
                        self.events.append(safe)
                        self.condition.notify_all()
            if not self.stopping or buffer.strip():
                raise ValueError
        except (OSError, ValueError, TypeError, AttributeError):
            with self.condition:
                self.error = (
                    self.error
                    or "Provider trace disconnected, overflowed or returned invalid metadata"
                )
                self.condition.notify_all()

    def barrier(self, observer):
        """A read-only provider request proves the stream is live on both sides."""
        with self.condition:
            before = len(self.events)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            observer.list_buckets()
            with self.condition:
                self.condition.wait(timeout=0.1)
                if self.error:
                    raise AssertionError(self.error)
                if any(v["api"] == "s3.ListBuckets" for v in self.events[before:]):
                    return len(self.events)
        raise AssertionError("Provider trace did not observe the read-only barrier")

    def assert_no_mutations(self, start, end):
        allowed = ("s3.Get", "s3.Head", "s3.List")
        assert not self.error
        assert all(row["api"].startswith(allowed) for row in self.events[start:end])

    def close(self):
        self.stopping = True
        matches = self.docker(
            "ps",
            "-aq",
            "--filter",
            "name=^/" + self.owner + "$",
            "--filter",
            "label=aep.upload.trace.owner=" + self.owner,
        ).split()
        if matches:
            assert len(matches) == 1
            self.docker("stop", "--time", "2", self.owner)
            self.docker("rm", "--volumes", self.owner)
        if self.child is not None:
            self.child.wait(timeout=10)
            self.reader.join(timeout=10)
            assert not self.reader.is_alive()
            self.child.stdout.close()
        assert not self.docker("ps", "-aq", "--filter", "name=^/" + self.owner + "$").strip()
        self.temporary.cleanup()
