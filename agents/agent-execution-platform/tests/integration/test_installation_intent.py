"""Native TLS Git reservation; fixture issuance is not installation-birth proof."""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import socket
import ssl
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import pytest
from tests.fixtures.installation_witness import WitnessPeer, observe_processes
from tests.integration.backend.test_credential_connections import observe_owned
from tests.integration.test_workspace_custody_s3 import objects as objects
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support.contracts import canonical_json
from ai_support.deployment_control.installation_git import InstallationGit
from ai_support.deployment_control.installation_intent import reserve_intent
from ai_support.deployment_control.installation_intent_state import IntentError, target_key

pytestmark = pytest.mark.local_network


class Fixture:
    def __init__(self, root, witness_peer):
        self.witness_peer = witness_peer
        self.root = root.resolve()
        self.root.chmod(0o700)
        self.git = str(Path(shutil.which("git")).resolve())
        self.exec_path = self.command("--exec-path").strip().decode()
        self.repo = self.root / "repo.git"
        self.command(
            "init", "--bare", "--object-format=sha1", "--initial-branch=main", str(self.repo)
        )
        tree = self.command("--git-dir=" + str(self.repo), "mktree", data=b"").strip().decode()
        self.original = (
            self.command(
                "--git-dir=" + str(self.repo), "commit-tree", tree, data=b"fixture predecessor\n"
            )
            .strip()
            .decode()
        )
        self.command("--git-dir=" + str(self.repo), "update-ref", "refs/heads/main", self.original)
        self.lock = threading.Lock()
        self.pushes = 0
        self.auth_failures = 0
        self.lose_response = False
        self.redirect = False
        self.hold_after_push = None
        self.after_update = threading.Event()
        self.advertisement_barrier = None
        self.credential = b"fixture:ephemeral-fixture-password"
        cert, key = certificate_material()
        self.ca = self.write("ca.pem", cert)
        self.key = self.write("key.pem", key)
        self.credential_file = self.write("credential", self.credential)
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass

            def handle_request(self):
                self.connection.settimeout(8)
                if (
                    self.headers.get("Authorization")
                    != "Basic " + base64.b64encode(fixture.credential).decode()
                ):
                    with fixture.lock:
                        fixture.auth_failures += 1
                    self.send_response(401)
                    self.end_headers()
                    return
                if fixture.redirect:
                    self.send_response(302)
                    self.send_header("Location", "https://127.0.0.1:1/disallowed")
                    self.end_headers()
                    return
                parsed = urlsplit(self.path)
                length = int(self.headers.get("Content-Length", "0"))
                assert 0 <= length <= 1_048_576
                raw = self.rfile.read(length)
                environment = fixture.environment()
                environment.update(
                    {
                        "GIT_PROJECT_ROOT": str(fixture.root),
                        "GIT_HTTP_EXPORT_ALL": "1",
                        "PATH_INFO": parsed.path,
                        "QUERY_STRING": parsed.query,
                        "REQUEST_METHOD": self.command,
                        "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                        "CONTENT_LENGTH": str(length),
                        "REMOTE_USER": "fixture",
                        "REMOTE_ADDR": "127.0.0.1",
                    }
                )
                response = subprocess.run(
                    [fixture.git, "http-backend"],
                    input=raw,
                    env=environment,
                    capture_output=True,
                    timeout=8,
                    check=True,
                ).stdout
                assert len(response) < 1_048_576
                if fixture.advertisement_barrier and parsed.query == "service=git-receive-pack":
                    fixture.advertisement_barrier.wait(5)
                is_push = self.command == "POST" and parsed.path.endswith("/git-receive-pack")
                if is_push:
                    with fixture.lock:
                        fixture.pushes += 1
                    # Independent fixture inspection happens after the real server
                    # completed receive-pack, never in place of the product push.
                    if fixture.head() != fixture.original:
                        fixture.after_update.set()
                    if fixture.hold_after_push:
                        fixture.hold_after_push.wait(5)
                    if fixture.lose_response:
                        self.connection.shutdown(socket.SHUT_RDWR)
                        self.connection.close()
                        return
                headers, body = response.split(b"\r\n\r\n", 1)
                self.send_response(200)
                for line in headers.split(b"\r\n"):
                    name, value = line.decode("ascii").split(":", 1)
                    self.send_header(name, value.strip())
                self.end_headers()
                self.wfile.write(body)

            do_GET = handle_request
            do_POST = handle_request

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = False
        self.server.block_on_close = True
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.ca, self.key)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.url = "https://127.0.0.1:" + str(self.server.server_port) + "/repo.git"
        observe_owned(
            "installation-git-created",
            port=self.server.server_port,
            thread=self.thread.ident,
            directory=str(self.root),
        )

    def environment(self):
        return {
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.root),
            "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_AUTHOR_NAME": "fixture",
            "GIT_COMMITTER_NAME": "fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_AUTHOR_DATE": "1700000000 +0000",
            "GIT_COMMITTER_DATE": "1700000000 +0000",
        }

    def command(self, *args, data=None):
        return subprocess.run(
            [self.git, *args],
            input=data,
            env=self.environment(),
            capture_output=True,
            timeout=8,
            check=True,
        ).stdout

    def write(self, name, raw):
        path = self.root / name
        path.write_bytes(raw)
        path.chmod(0o600)
        return path

    def head(self):
        return (
            self.command("--git-dir=" + str(self.repo), "rev-parse", "refs/heads/main")
            .strip()
            .decode()
        )

    def append(self, path, raw):
        """Declared unrelated-writer/fault injection, after original reservation."""
        args = ("--git-dir=" + str(self.repo),)
        parent = self.head()
        self.command(*args, "read-tree", parent)
        blob = self.command(*args, "hash-object", "-w", "--stdin", data=raw).strip().decode()
        self.command(*args, "update-index", "--add", "--cacheinfo", "100644," + blob + "," + path)
        tree = self.command(*args, "write-tree").strip().decode()
        commit = (
            self.command(*args, "commit-tree", tree, "-p", parent, data=b"fixture later writer\n")
            .strip()
            .decode()
        )
        self.command(*args, "update-ref", "refs/heads/main", commit, parent)
        return commit

    def state(self, name="custody", *, cluster="fixture-immutable-cluster-uid"):
        root = self.root / name
        root.mkdir(mode=0o700)
        intent = {
            "installation_id": str(uuid.uuid4()),
            "operation_id": str(uuid.uuid4()),
            "created_at": "2026-12-06T00:00:00Z",
            "cluster_uid": cluster,
            "deployment_id": "fixture-deployment",
            "environment_id": "dev",
            "release_namespace": "aep",
            "release_name": "platform",
            "control_namespace": "aep-control",
            "source_revision": "1" * 40,
            "release_sha256": "2" * 64,
            "configuration_sha256": "3" * 64,
            "owner": "helm",
            "recovery_references": ["original-recovery-record"],
        }
        key = target_key(intent)
        record = {
            "format": "aep.installation-reservation.v3",
            "witness": dict(self.witness_peer.location),
            "custody_directory": str(root),
            "intent": intent,
            "repository": {
                "url": self.url,
                "ref": "refs/heads/main",
                "prefix": "installation-intents",
            },
            "transport": {
                "git_executable": self.git,
                "git_exec_path": self.exec_path,
                "ca_file": str(self.ca),
                "ca_sha256": hashlib.sha256(self.ca.read_bytes()).hexdigest(),
                "credential_file": str(self.credential_file),
            },
            "expected_head": self.original,
            "candidate_commit": None,
            "phase": "bound",
        }
        self.store(root, key, record)
        lock = root / (key + ".lock")
        lock.write_bytes(b"")
        lock.chmod(0o600)
        return root, key, record

    def store(self, root, key, record):
        path = root / (key + ".json")
        path.write_bytes(canonical_json(record))
        path.chmod(0o600)

    def close(self):
        if self.hold_after_push:
            self.hold_after_push.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)
        assert not self.thread.is_alive()
        assert self.server.socket.fileno() == -1
        observe_owned("installation-git-absent", thread=self.thread.ident)


@pytest.fixture
def native(objects, monkeypatch):
    temporary = TemporaryDirectory(prefix="aep-installation-witness-")
    directory = Path(temporary.name).resolve()
    try:
        with temporary:
            observe_owned("installation-directory-created", directory=str(directory))
            git_root, storage_root = directory / "git", directory / "storage"
            git_root.mkdir(mode=0o700)
            storage_root.mkdir(mode=0o700)
            with observe_processes(monkeypatch), WitnessPeer(objects, storage_root) as peer:
                fixture = Fixture(git_root, peer)
                try:
                    yield fixture
                finally:
                    fixture.close()
                    assert not list(fixture.root.glob("*/.installation-git-*"))
    finally:
        assert not directory.exists()
        observe_owned("installation-directory-absent", directory=str(directory))


def call(native, root, key, event=None):
    witness = native.witness_peer.owner()
    try:
        return reserve_intent(root, key, cancel_event=event or threading.Event(), witness=witness)
    finally:
        assert witness.close()


def test_native_reservation_and_exact_replay(native, monkeypatch):
    root, key, record = native.state()
    # Ambient configuration and credentials cannot alter the closed child.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "http.proxy")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    first = call(native, root, key)
    assert first.outcome == "observed"
    assert first.operation_id == record["intent"]["operation_id"]
    assert first.candidate_commit == native.head()
    assert native.pushes == 1
    assert call(native, root, key) == first
    assert native.pushes == 1
    command = ("--git-dir=" + str(native.repo),)
    commit = native.command(*command, "cat-file", "commit", native.head())
    assert commit.count(b"\nparent ") == 1
    assert ("parent " + native.original + "\n").encode() in commit
    path = "installation-intents/" + key + ".json"
    assert (
        native.command(
            *command, "diff-tree", "--no-commit-id", "--name-status", "-r", native.head()
        )
        == ("A\t" + path + "\n").encode()
    )
    assert native.command(*command, "show", native.head() + ":" + path) == canonical_json(
        record["intent"]
    )
    assert record["intent"]["configuration_sha256"].encode() in native.command(
        *command, "show", native.head() + ":" + path
    )
    assert json.loads((root / (key + ".json")).read_bytes())["phase"] == "observed"


def test_actual_update_with_lost_reply_reconciles_original_commit(native):
    root, key, _ = native.state()
    native.lose_response = True
    first = call(native, root, key)
    assert native.after_update.is_set()
    assert first.outcome == "observed"
    assert first.candidate_commit == native.head()
    assert native.pushes == 1
    assert call(native, root, key) == first
    assert native.pushes == 1


def test_cancellation_after_remote_update_retains_original_attempt(native):
    root, key, _ = native.state()
    native.hold_after_push = threading.Event()
    native.lose_response = True
    cancelled = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(call, native, root, key, cancelled)
        assert native.after_update.wait(10)
        cancelled.set()
        result = future.result(timeout=10)
    assert result.outcome == "unknown"
    assert json.loads((root / (key + ".json")).read_bytes())["phase"] == "dispatched"
    native.hold_after_push.set()
    assert call(native, root, key).outcome == "observed"
    assert native.pushes == 1


def test_concurrent_different_intents_use_exact_old_head_cas(native):
    one = native.state("one")
    two = native.state("two", cluster="another-cluster")
    native.advertisement_barrier = threading.Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(call, native, *item[:2]) for item in (one, two)]
        results = [future.result(timeout=30) for future in futures]
    assert sum(result.outcome == "observed" for result in results) == 1
    assert {result.outcome for result in results} <= {"observed", "conflict", "unknown"}
    winner = next(result for result in results if result.outcome == "observed")
    assert native.head() == winner.candidate_commit
    assert native.pushes == 2


def test_later_unrelated_commit_preserves_original_observation(native):
    root, key, _ = native.state()
    first = call(native, root, key)
    later = native.append("unrelated.txt", b"unrelated later configuration\n")
    assert later != first.candidate_commit
    assert call(native, root, key) == first
    assert native.pushes == 1


def test_changed_then_restored_record_remains_unknown(native):
    root, key, record = native.state()
    assert call(native, root, key).outcome == "observed"
    path = "installation-intents/" + key + ".json"
    native.append(path, b"changed inventory\n")
    native.append(path, canonical_json(record["intent"]))
    assert call(native, root, key).outcome == "unknown"
    assert native.pushes == 1


def test_rewritten_branch_never_reinitializes(native):
    root, key, _ = native.state()
    first = call(native, root, key)
    native.command(
        "--git-dir=" + str(native.repo),
        "update-ref",
        "refs/heads/main",
        native.original,
        first.candidate_commit,
    )
    assert call(native, root, key).outcome == "unknown"
    assert native.pushes == 1


@pytest.mark.parametrize("kind", ["record", "non-tree-ancestor"])
def test_existing_inventory_cannot_be_adopted_by_new_original_state(native, kind):
    root, key, record = native.state()
    path = "installation-intents/" + key + ".json" if kind == "record" else "installation-intents"
    predecessor = native.append(path, canonical_json(record["intent"]))
    record["expected_head"] = predecessor
    native.store(root, key, record)
    with pytest.raises(IntentError):
        call(native, root, key)
    assert native.head() == predecessor
    assert native.pushes == 0


def test_stale_original_head_does_not_dispatch(native):
    root, key, _ = native.state()
    predecessor = native.append("unrelated.txt", b"another writer won before reservation\n")
    assert call(native, root, key).outcome == "conflict"
    assert native.head() == predecessor
    assert native.pushes == 0
    assert json.loads((root / (key + ".json")).read_bytes())["phase"] == "bound"


def test_history_exhaustion_remains_unknown_without_resending(native):
    root, key, _ = native.state()
    first = call(native, root, key)
    # Deliberately advance the actual fixture branch beyond the consumer's
    # declared history window; no synthetic product observation is supplied.
    commands = []
    for number in range(1, 259):
        message = ("fixture bounded-history writer " + str(number) + "\n").encode()
        parent = first.candidate_commit if number == 1 else ":" + str(number - 1)
        commands.append(
            (
                "commit refs/heads/main\nmark :"
                + str(number)
                + "\ncommitter fixture <fixture@example.invalid> 1700000000 +0000\ndata "
                + str(len(message))
                + "\n"
            ).encode()
            + message
            + ("from " + parent + "\n\n").encode()
        )
    native.command(
        "--git-dir=" + str(native.repo), "fast-import", "--quiet", data=b"".join(commands)
    )
    assert call(native, root, key).outcome == "unknown"
    assert native.pushes == 1


@pytest.mark.parametrize(
    "fault",
    ["missing", "copied", "unknown-field", "wrong-key", "symlink", "mode", "candidate-tamper"],
)
def test_protected_state_refusals_do_not_push(native, fault):
    root, key, record = native.state()
    path = root / (key + ".json")
    if fault == "missing":
        path.unlink()
    elif fault == "copied":
        destination = native.root / "copied"
        shutil.copytree(root, destination)
        root = destination
    elif fault == "unknown-field":
        record["fresh"] = True
        native.store(root, key, record)
    elif fault == "wrong-key":
        record["intent"]["cluster_uid"] = "wrong"
        native.store(root, key, record)
    elif fault == "symlink":
        moved = root / "moved"
        path.rename(moved)
        path.symlink_to(moved)
    elif fault == "mode":
        path.chmod(0o644)
    else:
        record.update(phase="prepared", candidate_commit="0" * 40)
        native.store(root, key, record)
    with pytest.raises(IntentError):
        call(native, root, key)
    assert native.head() == native.original
    assert native.pushes == 0


@pytest.mark.parametrize("fault", ["redirect", "auth", "ca"])
def test_transport_refusal_before_dispatch(native, fault):
    root, key, record = native.state()
    if fault == "redirect":
        native.redirect = True
    elif fault == "auth":
        native.credential_file.write_bytes(b"fixture:wrong-fixture-password")
    else:
        native.ca.write_bytes(certificate_material()[0])
    with pytest.raises(IntentError):
        call(native, root, key)
    assert native.pushes == 0
    assert json.loads((root / (key + ".json")).read_bytes())["phase"] == "bound"


def test_prior_dispatched_but_unobserved_attempt_never_resends(native):
    root, key, record = native.state()
    # Synthetic interrupted predecessor: no claim that fixture creation is a
    # product-issued operation or actual remote delivery.
    record.update(phase="dispatched", candidate_commit="4" * 40)
    native.store(root, key, record)
    assert call(native, root, key).outcome == "unknown"
    assert native.pushes == 0
    assert native.head() == native.original


def test_duplicate_owner_lock_fails_without_io(native):
    import fcntl

    root, key, _ = native.state()
    with (root / (key + ".lock")).open("rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(IntentError):
            call(native, root, key)
    assert native.pushes == 0


@pytest.mark.parametrize("fault", ["cancel", "deadline"])
def test_final_workspace_cleanup_cannot_admit_observed_result(native, monkeypatch, fault):
    root, key, _ = native.state()
    assert call(native, root, key).outcome == "observed"
    event = threading.Event()
    original = InstallationGit.close

    def finish(owner):
        original(owner)
        if fault == "cancel":
            event.set()
        else:
            owner.deadline = 0

    monkeypatch.setattr(InstallationGit, "close", finish)
    assert call(native, root, key, event).outcome == "unknown"
    assert native.pushes == 1
    assert json.loads((root / (key + ".json")).read_bytes())["phase"] == "observed"
