"""Finite trusted Git plumbing with closed HTTPS transport and cleanup custody."""

from __future__ import annotations

import base64
import hashlib
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from datetime import datetime
from pathlib import Path

from ai_support.contracts import canonical_json

from .installation_intent_state import IntentError, digest, protected, require

OUTPUT_LIMIT = 262_144
HISTORY_LIMIT = 256


class GitCleanupPending(RuntimeError):
    def __init__(self, owner):
        super().__init__("installation_git_cleanup_pending")
        self.owner = owner


class InstallationGit:
    """Synchronous single-owner object; caller retains owner on cleanup failure.

    The host must bound aggregate workspace storage externally. Per-file limits
    and output limits do not provide a filesystem quota or RAM reservation.
    """

    def __init__(self, state, cancel_event):
        self.state, self.cancel = state, cancel_event
        self.deadline = time.monotonic() + 90
        self.child = None
        self.directory = None
        self.environment = {}

    def __enter__(self):
        config = self.state.value["transport"]
        credential = protected(Path(config["credential_file"]), 4096)
        require(credential.count(b":") >= 1 and b"\n" not in credential and b"\r" not in credential)
        require(all(32 <= c < 127 for c in credential))
        username, password = credential.split(b":", 1)
        require(username and password)
        ca = protected(Path(config["ca_file"]), 262_144)
        require(hashlib.sha256(ca).hexdigest() == digest(config["ca_sha256"]))
        self.executable = config["git_executable"]
        require(Path(self.executable).is_file() and os.access(self.executable, os.X_OK))
        require(Path(config["git_exec_path"]).is_dir())
        self.directory = Path(tempfile.mkdtemp(prefix=".installation-git-", dir=self.state.root))
        try:
            ca_path = self.directory / "ca.pem"
            ca_path.write_bytes(ca)
            ca_path.chmod(0o600)
            empty = self.directory / "empty"
            empty.mkdir(mode=0o700)
            settings = [
                ("protocol.allow", "never"),
                ("protocol.https.allow", "always"),
                ("protocol.version", "0"),
                ("http.sslVerify", "true"),
                ("http.sslCAInfo", str(ca_path)),
                ("http.proxy", ""),
                ("http.followRedirects", "false"),
                ("http.extraHeader", ""),
                (
                    "http.extraHeader",
                    "Authorization: Basic " + base64.b64encode(credential).decode("ascii"),
                ),
                ("http.lowSpeedLimit", "1"),
                ("http.lowSpeedTime", "10"),
                ("credential.helper", ""),
                ("core.askPass", ""),
                ("core.hooksPath", str(empty)),
                ("core.attributesFile", "/dev/null"),
                ("core.fsmonitor", "false"),
                ("core.untrackedCache", "false"),
                ("gc.auto", "0"),
                ("maintenance.auto", "false"),
                ("fetch.fsckObjects", "true"),
                ("transfer.fsckObjects", "true"),
                ("fetch.recurseSubmodules", "false"),
                ("submodule.recurse", "false"),
                ("commit.gpgSign", "false"),
                ("tag.gpgSign", "false"),
            ]
            self.environment = {
                "PATH": config["git_exec_path"] + ":/usr/bin:/bin",
                "HOME": str(empty),
                "XDG_CONFIG_HOME": str(empty),
                "LC_ALL": "C",
                "TZ": "UTC",
                "GIT_EXEC_PATH": config["git_exec_path"],
                "GIT_TEMPLATE_DIR": str(empty),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_SYSTEM": "/dev/null",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_ASKPASS": "/usr/bin/false",
                "GIT_NO_REPLACE_OBJECTS": "1",
                "GIT_NO_LAZY_FETCH": "1",
                "GIT_ATTR_NOSYSTEM": "1",
                "GIT_CONFIG_COUNT": str(len(settings)),
                "GIT_INDEX_FILE": str(self.directory / "index"),
            }
            for index, (key, value) in enumerate(settings):
                self.environment["GIT_CONFIG_KEY_" + str(index)] = key
                self.environment["GIT_CONFIG_VALUE_" + str(index)] = value
            self.repo = self.directory / "objects.git"
            self.run(
                "init", "--bare", "--object-format=sha1", "--initial-branch=unused", str(self.repo)
            )
            return self
        except BaseException:
            self.close()
            raise

    def _present(self):
        if self.child is None:
            return False
        self.child.poll()
        try:
            os.killpg(self.child.pid, 0)
        except ProcessLookupError:
            return False if self.child.poll() is not None else None
        except PermissionError:
            # A probe can be inconclusive while an owned process exits. It is
            # never evidence of absence; retain custody and observe within the
            # existing cleanup budget. Actual signal-delivery denial propagates.
            return None
        return True

    def stop(self):
        """Cleanup only, including descendants; never rerun the Git operation."""
        try:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                until = time.monotonic() + 0.5
                sent = False
                present = None
                while time.monotonic() < until:
                    present = self._present()
                    if present is False:
                        break
                    if present is True and not sent:
                        with suppress(ProcessLookupError):
                            os.killpg(self.child.pid, sig)
                        sent = True
                    time.sleep(0.005)
                if present is False:
                    break
            if self._present() is not False:
                return False
            if self.child is not None:
                require(self.child.poll() is not None)
                for stream in (self.child.stdin, self.child.stdout, self.child.stderr):
                    stream.close()
                self.child = None
            return True
        except OSError:
            return False

    def close(self):
        if not self.stop():
            raise GitCleanupPending(self)
        self.environment.clear()
        if self.directory is not None:
            shutil.rmtree(self.directory)
            self.directory = None

    def __exit__(self, *args):
        self.close()

    def _check(self, deadline):
        require(not self.cancel.is_set() and time.monotonic() < deadline)

    def run(self, *arguments, data=b"", identity=None):
        require(self.child is None and type(data) is bytes and len(data) <= OUTPUT_LIMIT)
        deadline = min(self.deadline, time.monotonic() + 25)
        self._check(deadline)
        env = dict(self.environment)
        if identity:
            env.update(identity)
        try:
            self.child = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).with_name("_installation_git_child.py")),
                    self.executable,
                    *arguments,
                ],
                cwd=self.directory,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                close_fds=True,
            )
            child = self.child
            streams = [child.stdout, child.stderr]
            for stream in (child.stdin, *streams):
                os.set_blocking(stream.fileno(), False)
            pending = memoryview(data)
            if not pending:
                child.stdin.close()
            output, total = bytearray(), 0
            while True:
                self._check(deadline)
                readers, writers, _ = select.select(
                    streams, [child.stdin] if pending else [], [], 0.01
                )
                if writers:
                    try:
                        count = os.write(child.stdin.fileno(), pending[:4096])
                    except BlockingIOError:
                        count = 0
                    pending = pending[count:]
                    if not pending:
                        child.stdin.close()
                for stream in readers:
                    try:
                        chunk = os.read(stream.fileno(), 4096)
                    except BlockingIOError:
                        continue
                    if not chunk:
                        streams.remove(stream)
                        continue
                    total += len(chunk)
                    require(total <= OUTPUT_LIMIT)
                    if stream is child.stdout:
                        output.extend(chunk)
                code = child.poll()
                if code is not None and not streams:
                    require(code == 0 and not pending)
                    self._check(deadline)
                    break
        except (OSError, ValueError):
            raise IntentError() from None
        finally:
            if not self.stop():
                raise GitCleanupPending(self)
        self._check(min(deadline, self.deadline))
        return bytes(output)

    def git(self, *args, **kwargs):
        return self.run("--git-dir=" + str(self.repo), *args, **kwargs)

    def fetch(self):
        repo = self.state.value["repository"]
        self.git(
            "fetch",
            "--no-tags",
            "--no-write-fetch-head",
            "--no-recurse-submodules",
            "--depth=" + str(HISTORY_LIMIT),
            repo["url"],
            "+" + repo["ref"] + ":refs/aep/observed",
        )
        return digest(
            self.git("rev-parse", "--verify", "refs/aep/observed^{commit}").strip().decode("ascii"),
            40,
        )

    def candidate(self):
        value = self.state.value
        head = value["expected_head"]
        path = value["repository"]["prefix"] + "/" + self.state.key + ".json"
        # Each ancestor must be an ordinary tree, and the exact path absent.
        parts = path.split("/")
        for index in range(1, len(parts) + 1):
            entry = self.git("ls-tree", "-z", head, "--", "/".join(parts[:index]))
            if entry:
                require(
                    index < len(parts)
                    and entry.startswith(b"040000 tree ")
                    and entry.count(b"\0") == 1
                )
        self.git("read-tree", head)
        blob = digest(
            self.git("hash-object", "-w", "--stdin", data=canonical_json(value["intent"]))
            .strip()
            .decode("ascii"),
            40,
        )
        self.git("update-index", "--add", "--cacheinfo", "100644," + blob + "," + path)
        tree = digest(self.git("write-tree").strip().decode("ascii"), 40)
        stamp = (
            str(int(datetime.fromisoformat(value["intent"]["created_at"]).timestamp())) + " +0000"
        )
        identity = {
            "GIT_AUTHOR_NAME": "AEP installation",
            "GIT_AUTHOR_EMAIL": "installation@aep.invalid",
            "GIT_COMMITTER_NAME": "AEP installation",
            "GIT_COMMITTER_EMAIL": "installation@aep.invalid",
            "GIT_AUTHOR_DATE": stamp,
            "GIT_COMMITTER_DATE": stamp,
        }
        commit = self.git(
            "-c",
            "i18n.commitEncoding=UTF-8",
            "commit-tree",
            tree,
            "-p",
            head,
            data=("AEP installation intent " + self.state.key + "\n").encode("ascii"),
            identity=identity,
        )
        return digest(commit.strip().decode("ascii"), 40)

    def push(self, candidate):
        value = self.state.value
        repo = value["repository"]
        self.git(
            "push",
            "--atomic",
            "--no-verify",
            "--porcelain",
            "--force-with-lease=" + repo["ref"] + ":" + value["expected_head"],
            repo["url"],
            candidate + ":" + repo["ref"],
        )

    def observed(self, head, candidate):
        # Walk at most the fetched history. Exhaustion/shallow boundaries do not
        # prove absence, and matching blob contents alone cannot prove ancestry.
        history = self.git("rev-list", "--max-count=" + str(HISTORY_LIMIT), head).splitlines()
        if candidate.encode("ascii") not in history:
            return False
        path = self.state.value["repository"]["prefix"] + "/" + self.state.key + ".json"
        original = self.git("ls-tree", "-z", candidate, "--", path)
        require(original.startswith(b"100644 blob ") and original.count(b"\0") == 1)
        require(
            self.git("cat-file", "blob", candidate + ":" + path)
            == canonical_json(self.state.value["intent"])
        )
        descendants = self.git(
            "rev-list", "--max-count=" + str(HISTORY_LIMIT), candidate + ".." + head
        ).splitlines()
        if len(descendants) >= HISTORY_LIMIT:
            return False
        # Conservatively reject merges whose additional history cannot preserve
        # the reservation, including delete/change followed by restoration.
        return all(
            self.git("ls-tree", "-z", digest(commit.decode("ascii"), 40), "--", path) == original
            for commit in descendants
        )
