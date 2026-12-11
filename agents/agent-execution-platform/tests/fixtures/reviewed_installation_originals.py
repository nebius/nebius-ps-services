"""Signed originals and an authenticated TLS GitHub protocol fixture.

Fixture setup signs original bytes and describes repository responses; it never
invokes a product verifier or produces a verification/approval receipt. This is
synthetic integrity and review-correspondence evidence, not hosted repository,
release qualification, bootstrap issuance or installation authorization proof.
"""

from __future__ import annotations

import copy
import json
import os
import signal
import ssl
import subprocess
import threading
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.fixtures.product_preview_originals import produce
from tests.integration.backend.test_credential_connections import observe_owned
from tests.unit.test_configuration_assembly import signed
from tests.unit.test_configuration_references import documents
from tests.unit.test_configuration_review_evidence import FINAL, M, P, fixture_data, git_blob
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support.contracts import canonical_json


def resign_revision(original, **changes):
    revision = json.loads(original.raw_revision)
    revision.update(changes)
    raw = canonical_json(revision)
    public, digest, bundle = signed(raw)
    trust = json.loads(original.configuration_trust_policy)
    trust["trusted_keys"] = [
        {"signer_identity": original.configuration_signer_identity, "public_key_digest": digest}
    ]
    return replace(
        original,
        raw_revision=raw,
        configuration_trust_policy=canonical_json(trust),
        configuration_public_key_pem=public,
        configuration_bundle_bytes=bundle,
    )


@contextmanager
def owned_directory():
    temporary = TemporaryDirectory(prefix="aep-reviewed-originals-")
    directory = Path(temporary.name).resolve()
    try:
        with temporary:
            observe_owned("originals-directory-created", directory=str(directory))
            yield directory
    finally:
        assert not directory.exists()
        observe_owned("originals-directory-absent", directory=str(directory))


@contextmanager
def observed_children(monkeypatch, *, stop_verifier=False):
    original = subprocess.Popen
    children, verifier_directories, lock, received = [], set(), threading.Lock(), threading.Event()

    def launch(*args, **kwargs):
        child = original(*args, **kwargs)
        with lock:
            children.append(child)
        observe_owned("originals-child-created", pid=child.pid)
        argv = args[0] if args else kwargs.get("args", ())
        verifier = type(argv) in (tuple, list) and Path(argv[0]).name == "cosign"
        if verifier:
            directory = Path(argv[0]).parent
            with lock:
                verifier_directories.add(directory)
            observe_owned("originals-verifier-created", pid=child.pid, directory=str(directory))
        if stop_verifier and verifier and not received.is_set():
            # Declared process fault after spawning the actual pinned executable.
            # Product cancellation must own its termination and join.
            os.kill(child.pid, signal.SIGSTOP)
            received.set()
        return child

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "Popen", launch)
        try:
            yield received
        finally:
            failures = []
            for child in children:
                if child.poll() is None:
                    failures.append(child.pid)
                    child.kill()
                    child.wait(timeout=5)
                try:
                    os.kill(child.pid, 0)
                except ProcessLookupError:
                    observe_owned("originals-child-absent", pid=child.pid)
                else:
                    failures.append(child.pid)
            assert not failures, "Original-input owner failed to reap a child"
            for directory in verifier_directories:
                assert not directory.exists(), "Original verifier directory remains"
                observe_owned("originals-verifier-directory-absent", directory=str(directory))


class ReviewedOriginals:
    def __init__(
        self,
        directory,
        *,
        journal_service=None,
        application_wheel=None,
        local_enrollment=False,
        mcp_review=False,
        native_review=False,
    ):
        self.directory = directory
        self.server = self.thread = None
        self.calls, self.errors = [], []
        self.block_review = False
        self.received, self.release = threading.Event(), threading.Event()
        ca, private_key = certificate_material()
        paths = [directory / "certificate.pem", directory / "private.pem"]
        try:
            for path, raw in zip(paths, (ca, private_key), strict=True):
                path.write_bytes(raw)
                path.chmod(0o600)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(*paths)
        finally:
            for path in paths:
                path.unlink(missing_ok=True)
        self.arguments, self.data, _files = fixture_data(ca)
        self._credential = self.arguments["reader_credential"]
        self.arguments["prior_desired_commit_sha"] = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_GET(self):
                self.connection.settimeout(5)
                path = self.path.split("?", 1)[0]
                authenticated = self.headers.get("Authorization") == (
                    "Bearer " + outer._credential.decode()
                )
                raw_blob = "/git/blobs/" in path
                outer.calls.append(
                    {
                        "method": "GET",
                        "path": path,
                        "authenticated": authenticated,
                        "raw_blob": raw_blob,
                        "raw_accept": self.headers.get("Accept")
                        == "application/vnd.github.raw+json",
                        "version": self.headers.get("X-GitHub-Api-Version"),
                    }
                )
                try:
                    if not authenticated:
                        self.reply(403, b"denied")
                        return
                    if outer.block_review:
                        outer.received.set()
                        assert outer.release.wait(10)
                    value = outer.data.get(path)
                    if value is None:
                        self.reply(404, b"missing")
                        return
                    self.reply(200, value if type(value) is bytes else canonical_json(value))
                except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
                    pass
                except Exception as error:
                    outer.errors.append(type(error).__name__)

            def reply(self, status, raw):
                self.close_connection = True
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

        try:
            self.server = HTTPServer(("127.0.0.1", 0), Handler)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
            endpoint = "https://127.0.0.1:" + str(self.server.server_port)
            profile, _registry, _manifest = documents()
            repository = copy.deepcopy(profile["spec"]["configuration_repositories"][0])
            service = copy.deepcopy(
                next(
                    row
                    for row in profile["spec"]["services"]
                    if row["binding_id"] == repository["service_binding_id"]
                )
            )
            repository.update(
                repository_id="42",
                allowed_config_paths=[self.arguments["application_directory"]],
                max_operation_seconds=30,
            )
            reader = dict(
                service["secret_refs"][0], secret_name="reader", consumer_id="review-reader"
            )
            service.update(endpoint=endpoint, secret_refs=[reader])
            scope = {
                "kind": "deployment",
                "deployment_id": profile["metadata"]["name"],
                "environment_id": repository["environment_id"],
            }
            policy = json.loads(self.arguments["raw_policy"])
            policy.update(
                review_policy_id=repository["review_policy_id"],
                repository_binding_id=repository["binding_id"],
                service_binding_id=service["binding_id"],
                environment_id=repository["environment_id"],
                review_scope=scope,
            )
            self.arguments.update(
                raw_policy=canonical_json(policy),
                raw_repository_binding=canonical_json(repository),
                raw_service_binding=canonical_json(service),
                raw_reader_secret_ref=canonical_json(reader),
                raw_expected_review_scope=canonical_json(scope),
                expected_repository_binding_id=repository["binding_id"],
                expected_environment_id=repository["environment_id"],
                expected_deployment_id=profile["metadata"]["name"],
            )
            source = directory / "originals"
            source.mkdir(mode=0o700)
            self.signed = produce(
                source,
                configuration_repository=repository,
                configuration_service=service,
                journal_service=journal_service,
                application_wheel=application_wheel,
                local_enrollment=local_enrollment,
                mcp_review=mcp_review,
                native_review=native_review,
            )
            self.original = resign_revision(
                self.signed.original, commit_sha=M, review_evidence_id="reviewed-original-fixture"
            )
            self.arguments["raw_manifest"] = self.original.raw_manifest
            self.source(self.signed.source_files)
            self.thread = threading.Thread(
                target=self.server.serve_forever, kwargs={"poll_interval": 0.02}
            )
            self.thread.start()
            observe_owned(
                "originals-tls-created", port=self.server.server_port, thread=self.thread.ident
            )
        except BaseException:
            self.close()
            raise

    def source(self, files):
        """Declare actual provider blob originals before product observation."""
        self.files = tuple(files)
        rows = []
        for name, raw in files:
            blob = git_blob(raw)
            rows.append({"path": name, "mode": "100644", "type": "blob", "sha": blob})
            self.data[P + "/git/blobs/" + blob] = raw
        self.data[P + "/git/trees/" + FINAL]["tree"] = rows

    def review_inputs(self):
        from ai_support.deployment_control.installation_originals import InstallationReviewInputs

        values = {key: value for key, value in self.arguments.items() if key != "raw_manifest"}
        return InstallationReviewInputs(review_evidence_id="reviewed-original-fixture", **values)

    def workspace(self):
        target = self.directory / "operation"
        target.mkdir(mode=0o700)
        return target

    def close(self):
        self.release.set()
        if self.server is not None:
            if self.thread is not None and self.thread.is_alive():
                self.server.shutdown()
            self.server.server_close()
            assert self.server.fileno() == -1
        if self.thread is not None:
            self.thread.join(5)
            assert not self.thread.is_alive()
            observe_owned("originals-tls-absent", thread=self.thread.ident)
        assert not self.errors, "Original-input TLS fixture failed outside its declared fault"
