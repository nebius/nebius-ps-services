"""Owned local TLS object peer and explicitly provisioned original pin/genesis.

The peer is a protocol double, not qualification of a provider's IAM, durability
or conditional atomicity. It never performs a product journal publication.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import ssl
import threading
import time
import uuid
from contextlib import suppress
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from tests.fixtures.component_journal import ComponentJournal, ComponentMigrationJournal
from tests.fixtures.foundation import protected_file
from tests.fixtures.lifecycle_identity import Issuer
from tests.integration.backend.test_local_operators import World

from ai_support.contracts import canonical_json
from ai_support.local_operators.journal import (
    ZERO,
    JournalBinding,
    ObjectVersion,
    full_scope,
    identity,
    pin_name,
)


def expires():
    return datetime.now(UTC) + timedelta(seconds=55)


class JournalPeer:
    def __init__(self, directory):
        self.server = self.thread = None
        self.lock = threading.Lock()
        self.objects, self.events = {}, []
        self.enabled = True
        self.drop_kind = None
        self.tamper_version = None
        self.null_version = False
        self.before_put = None
        self.after_get_snapshot = None
        self.credentials = {
            "access_key_id": secrets.token_hex(16),
            "secret_access_key": secrets.token_hex(32),
            "session_token": None,
        }
        issuer = Issuer(directory)
        certificate, key, _, _ = issuer.issue(server=True)
        self.ca_file = issuer.path
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_GET(self):
                self.respond()

            def do_PUT(self):
                self.respond()

            def respond(self):
                self.connection.settimeout(5)
                target = urlsplit(self.path)
                query = parse_qs(target.query, keep_blank_values=True)
                authorized = self.headers.get("Authorization", "").startswith(
                    "AWS4-HMAC-SHA256 Credential=" + outer.credentials["access_key_id"] + "/"
                )
                if not authorized or not target.path.startswith("/journal-fixture"):
                    self.reply(403, b"<Error><Code>AccessDenied</Code></Error>")
                    return
                object_key = target.path.removeprefix("/journal-fixture/")
                requested = query.get("versionId", [None])[0]
                with outer.lock:
                    outer.events.append((self.command, object_key, requested))
                if self.command == "GET" and "versioning" in query:
                    status = "Enabled" if outer.enabled else "Suspended"
                    self.reply(
                        200,
                        (
                            '<VersioningConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Status>'
                            + status
                            + "</Status></VersioningConfiguration>"
                        ).encode(),
                    )
                    return
                if self.command == "PUT":
                    lengths = self.headers.get_all("Content-Length", [])
                    if (
                        len(lengths) != 1
                        or not lengths[0].isdigit()
                        or not 0 < int(lengths[0]) <= 16384
                    ):
                        self.reply(400)
                        return
                    raw = self.rfile.read(int(lengths[0]))
                    if len(raw) != int(lengths[0]):
                        self.reply(400)
                        return
                    if outer.before_put is not None:
                        outer.before_put(object_key)
                    with outer.lock:
                        values = outer.objects.get(object_key, [])
                        current = values[-1] if values else None
                        create = self.headers.get("If-None-Match") == "*"
                        match = self.headers.get("If-Match")
                        if (not create and match is None) or (create and match is not None):
                            self.reply(400)
                            return
                        if (create and current) or (
                            match is not None and (current is None or match != current[2])
                        ):
                            self.reply(412, b"<Error><Code>PreconditionFailed</Code></Error>")
                            return
                        version_id, _, etag = outer.provision(object_key, raw)
                        kind = "head" if object_key.endswith("/head") else "entry"
                        if outer.drop_kind == kind:
                            outer.drop_kind = None
                            self.close_connection = True
                            return
                    self.reply(200, version_id=version_id, etag=etag)
                    return
                with outer.lock:
                    values = outer.objects.get(object_key, [])
                    row = (
                        next((item for item in values if item[0] == requested), None)
                        if requested
                        else (values[-1] if values else None)
                    )
                if outer.after_get_snapshot is not None:
                    outer.after_get_snapshot(object_key, requested)
                if row is None:
                    self.reply(404, b"<Error><Code>NoSuchKey</Code></Error>")
                    return
                version_id, raw, etag = row
                if version_id == outer.tamper_version:
                    raw = b"X" * len(raw)
                self.reply(200, raw, version_id=version_id, etag=etag)

            def reply(self, status, raw=b"", *, version_id=None, etag=None):
                # Keep one final response per connection as before HTTP/1.1;
                # malformed/unread bodies must not become a subsequent request.
                self.close_connection = True
                self.send_response(status)
                self.send_header("Connection", "close")
                self.send_header("Content-Length", str(len(raw)))
                if version_id is not None:
                    self.send_header(
                        "x-amz-version-id", "null" if outer.null_version else version_id
                    )
                if etag is not None:
                    self.send_header("ETag", etag)
                self.end_headers()
                self.wfile.write(raw)

        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(certificate, key)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
            self.port = self.server.server_port
            self.thread = threading.Thread(
                target=self.server.serve_forever, kwargs={"poll_interval": 0.05}
            )
            self.thread.start()
        except BaseException:
            self.close()
            raise

    def provision(self, key, raw):
        """Declared installation fixture operation, never part of the product flow."""
        row = (uuid.uuid4().hex, raw, '"' + hashlib.sha256(raw).hexdigest() + '"')
        self.objects.setdefault(key, []).append(row)
        return row

    def close(self):
        if self.server is not None:
            if self.thread is not None and self.thread.is_alive():
                self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread is not None:
            if self.thread.ident is not None:
                self.thread.join(8)
            assert not self.thread.is_alive()


class JournalWorld:
    def __init__(self, database, directory):
        self.base = self.peer = self.operator = self.runtime = None
        try:
            self.base = World(database, directory)
            self.peer = JournalPeer(directory)
            profile = json.loads(self.base.profile)
            ref = {
                "namespace_ref": "control",
                "secret_name": "journal-credential",
                "key": "credentials",
                "consumer_id": "local-journal",
            }
            service = {
                "binding_id": "local-journal",
                "kind": "object_storage",
                "endpoint": "https://localhost:" + str(self.peer.port),
                "secret_refs": [ref],
                "scope_profile_id": "journal",
                "capability_profile_id": "regular-versioned",
                "residency": "local-fixture",
            }
            profile["spec"]["services"].append(service)
            profile["spec"]["recovery"]["journal_binding_id"] = service["binding_id"]
            self.profile = canonical_json(profile)
            self.scope = replace(
                self.base.scope, profile_sha256=hashlib.sha256(self.profile).hexdigest()
            )
            # Configuration setup precedes any enrollment/audit workflow. The
            # platform anchor has no profile field and the exact scope key stays.
            self.base.scope = self.base.owner.scope = self.base.auth.scope = self.scope
            self.base.profile = self.profile
            uid = self._secret(
                ref["secret_name"], ref["key"], canonical_json(self.peer.credentials)
            )
            values = {
                "format": "aep.local-journal-binding.v1",
                "service_binding_id": service["binding_id"],
                "bucket": "journal-fixture",
                "bucket_kind": "regular",
                "region": "fixture-region",
                "key_prefix": "journal",
                "credential_secret_ref": ref,
                "credential_secret_uid": uid,
                "ca_file": str(self.peer.ca_file),
                "ca_sha256": hashlib.sha256(self.peer.ca_file.read_bytes()).hexdigest(),
            }
            self.binding_raw = canonical_json(values)
            self.binding = JournalBinding.from_profile(self.profile, self.scope, self.binding_raw)
            self.pin = {
                "format": "aep.local-journal-initialization.v1",
                "identity": identity(self.scope),
                "initialization_id": uuid.uuid4().hex,
                "profile_sha256": self.scope.profile_sha256,
                "service_binding_id": service["binding_id"],
                "endpoint": service["endpoint"],
                "region": values["region"],
                "bucket": values["bucket"],
                "key_prefix": values["key_prefix"],
                "head_key": self.binding.head_key(self.scope),
            }
            pin_raw = canonical_json(self.pin)
            pin_uid = self._secret(pin_name(self.scope), "initialization.json", pin_raw)
            genesis = {
                "format": "aep.local-journal-head.v1",
                "scope": full_scope(self.scope),
                "initialization_pin": self.pin,
                "revision": 1,
                "phase": "publishing",
                "sequence": 0,
                "event_sha256": ZERO,
                "entry": None,
                "freeze_id": None,
            }
            raw = canonical_json(genesis)
            version_id, _, _ = self.peer.provision(self.binding.head_key(self.scope), raw)
            self.locator = {
                "format": "aep.local-journal-installation.v1",
                "identity": identity(self.scope),
                "kubernetes_api_origin": self.base.runtime.api_origin,
                "namespace": self.scope.namespace,
                "pin_uid": pin_uid,
                "pin_sha256": hashlib.sha256(pin_raw).hexdigest(),
                "genesis_head": asdict(
                    ObjectVersion(
                        self.binding.head_key(self.scope),
                        version_id,
                        hashlib.sha256(raw).hexdigest(),
                        len(raw),
                    )
                ),
            }
            self.locator_file = directory / "journal-installation.json"
            protected_file(self.locator_file, canonical_json(self.locator))
            self.operator = ComponentMigrationJournal(
                self.scope,
                self.profile,
                self.binding_raw,
                self.locator_file,
                self.base.owner.custody,
                migration_binding=database.bindings["application"],
                migration_url=database.migration_urls["application_db"],
            )
            self.runtime = ComponentJournal(
                self.scope,
                self.profile,
                self.binding_raw,
                self.locator_file,
                self.base.owner.custody,
                pool=self.base.pool,
            )
        except BaseException:
            self.close()
            raise

    def _secret(self, name, key, raw):
        self.base.server.store(
            name,
            {
                "apiVersion": "v1",
                "kind": "Secret",
                "type": "Opaque",
                "immutable": True,
                "metadata": {"name": name, "namespace": self.scope.namespace},
                "data": {key: base64.b64encode(raw).decode()},
            },
        )
        return json.loads(self.base.server.objects[name].read_bytes())["metadata"]["uid"]

    def run(self, awaitable):
        return self.base.run(awaitable)

    def rows(self, query, parameters=()):
        return self.base.rows(query, parameters)

    def attach(self):
        return self.run(self.operator.attach_journal(expires()))

    def events(self):
        return self.rows(
            "SELECT sequence,event_sha256,record FROM aep.local_audit WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence"
        )

    def publish(self):
        return self.run(self.runtime.publish_next(expires()))

    def close(self):
        retained = [owner for owner in (self.runtime, self.operator) if owner is not None]
        delayed = False
        while retained:
            for owner in tuple(retained):
                # Keep both exact owners independently; exception is not reap.
                with suppress(Exception):
                    if owner.close():
                        retained.remove(owner)
            if retained:
                delayed = True
                time.sleep(0.1)
        try:
            if self.peer is not None:
                self.peer.close()
        finally:
            if self.base is not None:
                self.base.close()
        assert not delayed, "Journal fixture required delayed child cleanup"
