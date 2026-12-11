"""Synthetic originals and real TLS/MinIO owners for journal initialization.

Setup supplies a signed profile, existing namespaces and one immutable credential
Secret. It creates no pin, genesis, journal witness, locator or reservation state.
Declared wire faults exercise actual transports; they are not cloud qualification.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import multiprocessing
import os
import re
import signal
import socket
import threading
import uuid
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.fixtures.installation_issuer import IssuerFixture, IssuerGit, IssuerReview, digest
from tests.fixtures.installation_target import TargetPeer, protected
from tests.fixtures.installation_witness import WitnessPeer
from tests.fixtures.reviewed_installation_originals import observed_children
from tests.integration.backend.test_credential_connections import observe_owned

from ai_support.contracts import canonical_json
from ai_support.local_operators.inputs import RuntimeScope
from ai_support.local_operators.journal import InstallationLocator, JournalBinding, ObjectVersion
from ai_support.login_freshness import PinnedRecoveryGeneration


class JournalAPI(TargetPeer):
    """Namespaces and immutable Secrets share the exact origin, CA and token."""

    def __init__(self, directory, record_property):
        self.secrets = {}
        self.secret_events = []
        self.before_secret = self.after_secret = None
        super().__init__(directory, record_property)

    def store_secret(self, name, key, raw, *, uid=None):
        """Custodian credential setup or explicitly named out-of-band fault only."""
        value = {
            "apiVersion": "v1",
            "kind": "Secret",
            "type": "Opaque",
            "immutable": True,
            "metadata": {
                "name": name,
                "namespace": self.runtime.namespace,
                "uid": uid or str(uuid.uuid4()),
            },
            "data": {key: base64.b64encode(raw).decode("ascii")},
        }
        self.persist_secret(name, value)
        return value["metadata"]["uid"]

    def persist_secret(self, name, value):
        path = self.directory / (name + ".secret")
        protected(path, canonical_json(value))
        self.secrets[name] = path

    def secret(self, name):
        return json.loads(self.secrets[name].read_bytes())

    def serve_extension(self, handler):
        collection = "/api/v1/namespaces/" + self.runtime.namespace + "/secrets"
        if not (handler.path == collection or handler.path.startswith(collection + "/")):
            return False
        handler.connection.settimeout(4)
        name = handler.path.removeprefix(collection + "/")
        method = handler.command
        if self.before_secret is not None:
            self.before_secret(method, name)
        if method == "GET" and handler.path != collection:
            status, value = (200, self.secret(name)) if name in self.secrets else (404, {})
        elif method == "POST" and handler.path == collection:
            length = int(handler.headers.get("Content-Length", "0"))
            assert 0 < length <= 65536
            raw = handler.rfile.read(length)
            assert len(raw) == length
            value = json.loads(raw)
            metadata = value["metadata"]
            name = metadata["name"]
            journal = name.startswith("aep-local-journal.") and "/" not in name
            factor = re.fullmatch(r"aep-local-[a-f0-9]{32}", name) is not None
            assert journal or factor
            assert value["apiVersion"] == "v1" and value["kind"] == "Secret"
            assert value["type"] == "Opaque" and value["immutable"] is True
            assert metadata == {"name": name, "namespace": self.runtime.namespace}
            assert set(value["data"]) == {"initialization.json" if journal else "totp_seed"}
            if factor:
                assert len(base64.b64decode(value["data"]["totp_seed"], validate=True)) == 32
            assert "stringData" not in value
            if name in self.secrets:
                status, value = 409, {}
            else:
                value["metadata"]["uid"] = str(uuid.uuid4())
                self.persist_secret(name, value)
                status = 201
        else:
            status, value = 405, {}
        # Never persist credential payloads in observer records.
        self.secret_events.append((method, name, status))
        reply = None
        if self.after_secret is not None:
            reply = self.after_secret(method, name, status, copy.deepcopy(value))
        if reply is False:
            handler.close_connection = True
            with suppress(OSError):
                handler.connection.shutdown(socket.SHUT_RDWR)
            handler.connection.close()
        else:
            if reply is not None:
                status, value = reply
            handler.send(status, canonical_json(value))
        return True


def versions(peer, key):
    """Independent exact-key/version observation through the actual backend."""
    listing = peer.observer.list_object_versions(Bucket=peer.binding.bucket, Prefix=key)
    assert not listing.get("IsTruncated") and not listing.get("DeleteMarkers")
    rows = []
    for entry in listing.get("Versions", []):
        assert entry["Key"] == key
        version_id = entry["VersionId"]
        assert version_id and version_id != "null"
        result = peer.observer.get_object(Bucket=peer.binding.bucket, Key=key, VersionId=version_id)
        try:
            raw = result["Body"].read(16385)
            assert 0 < len(raw) <= 16384 and not result["Body"].read(1)
        finally:
            result["Body"].close()
        rows.append((version_id, json.loads(raw), result["ETag"], raw))
    assert len({row[0] for row in rows}) == len(rows)
    return rows


def _initialize_in_process(channel, arguments, binding, ca, resources):
    """A fresh real product process; never serialize credentials to argv/logs."""
    import pytest

    from ai_support import configuration_artifacts
    from ai_support.deployment_control import installation_journal
    from ai_support.deployment_control.installation_journal import initialize_installation_journal
    from ai_support.deployment_control.installation_witness import InstallationWitness
    from ai_support.local_operators.journal_storage import JournalStorage

    async def invoke():
        event = threading.Event()
        arguments["cancel_event"] = event
        arguments["witness"] = InstallationWitness(JournalStorage(binding, ca, digest(ca)))
        task = asyncio.current_task()
        loop = asyncio.get_running_loop()

        def interrupt():
            event.set()
            task.cancel()

        loop.add_signal_handler(signal.SIGTERM, interrupt)
        try:
            async with asyncio.timeout(120):
                result = await initialize_installation_journal(**arguments)
            return "observed", result.raw
        except asyncio.CancelledError:
            return "cancelled", None
        except Exception as error:
            return "unresolved", type(error).__name__
        finally:
            loop.remove_signal_handler(signal.SIGTERM)
            assert arguments["witness"].close(), "Child witness cleanup remains unresolved"

    try:
        with pytest.MonkeyPatch.context() as patch, observed_children(patch):
            if os.environ.get("AEP_TEST_ORIGINALS_INSTALLED", "0") == "0":
                # Same declared source-only package resource fixture as parent.
                patch.setattr(configuration_artifacts, "DATA", Path(resources))
            else:
                assert Path(resources) == configuration_artifacts.DATA
                assert (configuration_artifacts.DATA / "agent-runtime.uv.lock").is_file()
            observe_owned(
                "journal-process-product-origin",
                pid=os.getpid(),
                path=str(Path(installation_journal.__file__).resolve()),
            )
            result = asyncio.run(invoke())
        channel.send(result)
    finally:
        channel.close()


@contextmanager
def initializer_process(trial, root):
    """Own one spawn child and join it; teardown intervention fails the test."""
    from ai_support import configuration_artifacts

    arguments = trial.arguments(root)
    assert arguments.pop("witness").close()
    arguments.pop("cancel_event")
    context = multiprocessing.get_context("spawn")
    receive, send = context.Pipe(duplex=False)
    process = context.Process(
        target=_initialize_in_process,
        args=(
            send,
            arguments,
            trial.witness_peer.binding,
            trial.witness_peer.ca,
            str(configuration_artifacts.DATA),
        ),
    )
    pid = None
    try:
        process.start()
        pid = process.pid
        send.close()
        observe_owned("journal-child-created", pid=pid)
        yield process, receive
    finally:
        live = process.is_alive() if pid is not None else False
        if live:
            trial.target.release.set()
            trial.witness_peer.release.set()
            process.terminate()
            process.join(10)
            if process.is_alive():
                process.kill()
                process.join(5)
        if pid is not None:
            assert not process.is_alive(), "Owned initializer process remains"
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise AssertionError("Owned initializer PID remains")
            observe_owned("journal-child-absent", pid=pid)
        receive.close()
        send.close()
        process.close()
        assert not live, "Fixture intervened to stop an unfinished initializer"


class JournalFixture(IssuerFixture):
    def __init__(self, directory, git, review, target, witness_peer, verifier, service):
        super().__init__(directory, git, review, target, witness_peer, verifier)
        # The custodian pins the assembled profile, including the two derived
        # original digests. This is producer input, never a verification result.
        self.profile = canonical_json(review.signed.profile)
        self.scope = RuntimeScope.from_profile(
            self.profile,
            self.intent["deployment_id"],
            self.intent["environment_id"],
            PinnedRecoveryGeneration(uuid.uuid4().hex),
        )
        ref = service["secret_refs"][0]
        transport = witness_peer.binding
        credential_uid = target.store_secret(
            ref["secret_name"],
            ref["key"],
            canonical_json(
                {
                    "access_key_id": transport.access_key_id,
                    "secret_access_key": transport.secret_access_key,
                    "session_token": transport.session_token,
                }
            ),
        )
        self.binding_document = {
            "format": "aep.local-journal-binding.v1",
            "service_binding_id": service["binding_id"],
            "bucket": transport.bucket,
            "bucket_kind": "regular",
            "region": transport.region,
            "key_prefix": "journal_" + uuid.uuid4().hex,
            "credential_secret_ref": ref,
            "credential_secret_uid": credential_uid,
            "ca_file": str(witness_peer.directory / "ca.pem"),
            "ca_sha256": digest(witness_peer.ca),
        }
        self.binding_raw = canonical_json(self.binding_document)
        self.binding = JournalBinding.from_profile(self.profile, self.scope, self.binding_raw)
        self.identity = {
            "deployment_id": self.scope.deployment_id,
            "environment_id": self.scope.environment_id,
            "recovery_generation": self.scope.recovery_generation,
        }
        self.identity_hash = digest(canonical_json(list(self.identity.values())))
        self.pin_name = (
            "aep-local-journal." + self.identity_hash[:32] + "." + self.identity_hash[32:]
        )
        self.head_key = (
            self.binding_document["key_prefix"] + "/local-journal/" + self.identity_hash + "/head"
        )
        self.journal_key = transport.namespace + "/journal_initializations/" + self.identity_hash
        self.journal_authority = {
            "format": "aep.installation-journal-authority.v1",
            "original_authority_sha256": digest(canonical_json(self.authority)),
            "identity": self.identity,
            "initialization_id": str(uuid.uuid4()),
            "operation_id": str(uuid.uuid4()),
            "profile_sha256": digest(self.profile),
            "binding_sha256": digest(self.binding_raw),
        }
        self.planned_pin = {
            "format": "aep.local-journal-initialization.v1",
            "identity": self.identity,
            "initialization_id": self.journal_authority["initialization_id"],
            "profile_sha256": digest(self.profile),
            "service_binding_id": service["binding_id"],
            "endpoint": service["endpoint"],
            "region": transport.region,
            "bucket": transport.bucket,
            "key_prefix": self.binding_document["key_prefix"],
            "head_key": self.head_key,
        }
        self.planned_genesis = {
            "format": "aep.local-journal-head.v1",
            "scope": {**self.identity, "profile_sha256": digest(self.profile)},
            "initialization_pin": self.planned_pin,
            "revision": 1,
            "phase": "publishing",
            "sequence": 0,
            "event_sha256": "0" * 64,
            "entry": None,
            "freeze_id": None,
        }

    def provision(self, name="host-one", *, authority=None, journal_authority=None, binding=None):
        root = super().provision(name, authority=authority)
        protected(
            root / "journal-authority.json",
            canonical_json(
                self.journal_authority if journal_authority is None else journal_authority
            ),
        )
        protected(root / "journal-binding.json", self.binding_raw if binding is None else binding)
        assert sorted(path.name for path in root.iterdir()) == [
            "journal-authority.json",
            "journal-binding.json",
            "original-authority.json",
            "transport.json",
        ]
        return root

    def journal_versions(self):
        return versions(self.witness_peer, self.journal_key)

    def head_versions(self):
        return versions(self.witness_peer, self.head_key)

    def pin_posts(self):
        return [row for row in self.target.secret_events if row[0] == "POST"]

    def head_puts(self):
        return [
            r for r, _ in self.witness_peer.events if r.method == "PUT" and r.key == self.head_key
        ]

    def no_journal_effects(self, root):
        assert not self.pin_posts() and self.pin_name not in self.target.secrets
        assert not self.head_puts() and not self.head_versions()
        assert not (root / "journal-installation.json").exists()

    def observed_journal(self, root, result):
        assert type(result) is InstallationLocator
        assert self.git.pushes == 1
        self.unchanged_source()
        assert self.local(root)["phase"] == "observed"
        pin = self.target.secret(self.pin_name)
        pin_raw = base64.b64decode(pin["data"]["initialization.json"], validate=True)
        assert pin_raw == canonical_json(self.planned_pin)
        assert pin["metadata"]["namespace"] == self.scope.namespace
        heads = self.head_versions()
        assert len(heads) == 1 and heads[0][3] == canonical_json(self.planned_genesis)
        assert len(self.pin_posts()) == len(self.head_puts()) == 1
        assert self.head_puts()[0].create and self.head_puts()[0].if_match is None
        locator = {
            "format": "aep.local-journal-installation.v1",
            "identity": self.identity,
            "kubernetes_api_origin": self.target.api_origin,
            "namespace": self.scope.namespace,
            "pin_uid": pin["metadata"]["uid"],
            "pin_sha256": digest(pin_raw),
            "genesis_head": asdict(
                ObjectVersion(self.head_key, heads[0][0], digest(heads[0][3]), len(heads[0][3]))
            ),
        }
        assert result.raw == canonical_json(locator)
        path = root / "journal-installation.json"
        assert path.read_bytes() == result.raw and path.stat().st_mode & 0o777 == 0o600
        rows = self.journal_versions()
        assert len(rows) == 5
        assert {row[1]["phase"] for row in rows} == {
            "prepared",
            "pin_dispatched",
            "pin_observed",
            "genesis_dispatched",
            "complete",
        }
        assert all(row[3] == canonical_json(row[1]) for row in rows)
        for _version, document, _etag, _raw in rows:
            phase = document["phase"]
            assert document == {
                "format": "aep.installation-journal-witness.v1",
                "original_authority_sha256": digest(canonical_json(self.authority)),
                "journal_authority_sha256": digest(canonical_json(self.journal_authority)),
                "identity": self.identity,
                "initialization_id": self.journal_authority["initialization_id"],
                "operation_id": self.journal_authority["operation_id"],
                "target": self.authority["target"],
                "witness": self.authority["witness"],
                "pin_sha256": digest(pin_raw),
                "genesis_sha256": digest(heads[0][3]),
                "phase": phase,
                "pin_uid": pin["metadata"]["uid"]
                if phase in {"pin_observed", "genesis_dispatched", "complete"}
                else None,
                "genesis_head": locator["genesis_head"] if phase == "complete" else None,
                "installation": locator if phase == "complete" else None,
            }
        mutations = [
            r
            for r, status in self.witness_peer.events
            if r.method == "PUT" and r.key == self.journal_key and 200 <= status < 300
        ]
        assert len(mutations) == 5 and mutations[0].create
        assert all(r.if_match and not r.create for r in mutations[1:])
        assert all(row["authenticated"] and row["current"] for row in self.target.calls)
        assert {row["method"] for row in self.target.calls} <= {"GET", "POST"}
        return rows


@contextmanager
def journal_fixture(
    tmp_path,
    objects,
    monkeypatch,
    record_property,
    verifier,
    *,
    application_wheel=None,
    local_enrollment=False,
    mcp_review=False,
    native_review=False,
):
    directory = None
    try:
        with TemporaryDirectory(prefix="installation-journal-", dir=tmp_path) as value:
            directory = Path(value).resolve()
            directory.chmod(0o700)
            observe_owned("journal-directory-created", directory=str(directory))
            with observed_children(monkeypatch), ExitStack() as owners:
                for name in ("storage", "git", "review", "target"):
                    (directory / name).mkdir(mode=0o700)
                storage = owners.enter_context(WitnessPeer(objects, directory / "storage"))
                git = IssuerGit(
                    directory / "git", storage, inventory_ref="refs/heads/installations"
                )
                owners.callback(git.close)
                target = JournalAPI.__new__(JournalAPI)
                owners.callback(lambda: target.close() if hasattr(target, "release") else None)
                target.__init__(directory / "target", record_property)
                service = {
                    "binding_id": "local-journal",
                    "kind": "object_storage",
                    "endpoint": storage.binding.endpoint_url,
                    "secret_refs": [
                        {
                            "namespace_ref": "control",
                            "secret_name": "journal-credential",
                            "key": "credentials",
                            "consumer_id": "local-journal",
                        }
                    ],
                    "scope_profile_id": "journal",
                    "capability_profile_id": "regular-versioned",
                    "residency": "local-fixture",
                }
                review = IssuerReview(
                    directory / "review",
                    journal_service=service,
                    application_wheel=application_wheel,
                    local_enrollment=local_enrollment,
                    mcp_review=mcp_review,
                    native_review=native_review,
                )
                owners.callback(review.close)
                trial = JournalFixture(directory, git, review, target, storage, verifier, service)
                record_property(
                    "journal_resources_created",
                    json.dumps(
                        {
                            "process_id": os.getpid(),
                            "directory": str(directory),
                            "ports": [
                                git.server.server_port,
                                review.server.server_port,
                                storage.server.server_port,
                            ],
                            "threads": [
                                git.thread.ident,
                                review.thread.ident,
                                storage.thread.ident,
                            ],
                        },
                        sort_keys=True,
                    ),
                )
                try:
                    yield trial
                finally:
                    target.release.set()
                    review.release.set()
                    storage.release.set()
                    if git.hold_after_push:
                        git.hold_after_push.set()
            assert not list(directory.rglob(".installation-git-*")), "Git owner workspace remains"
            record_property(
                "journal_resources_closed",
                json.dumps(
                    {
                        "directory": str(directory),
                        "process_id": os.getpid(),
                        "threads_alive": [
                            git.thread.is_alive(),
                            review.thread.is_alive(),
                            storage.thread.is_alive(),
                        ],
                        "listener_filenos": [
                            git.server.fileno(),
                            review.server.fileno(),
                            storage.server.fileno(),
                        ],
                    },
                    sort_keys=True,
                ),
            )
    finally:
        if directory is not None:
            assert not directory.exists(), "Journal runtime credential directory remains"
            record_property("journal_directory_absent", str(directory))
            observe_owned("journal-directory-absent", directory=str(directory))
