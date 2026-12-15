"""Synthetic originals and actual PostgreSQL TLS, never issued product results.

Setup may provision schema and custodian inputs. It never precreates the platform
anchor or attachment for producer acceptance. Local TLS is not cloud qualification.
"""

from __future__ import annotations

import copy
import json
import uuid
from contextlib import contextmanager, suppress
from pathlib import Path

from tests.fixtures.foundation import DatabaseFixture, docker, protected_file
from tests.fixtures.installation_issuer import digest
from tests.fixtures.installation_journal import journal_fixture, versions
from tests.fixtures.lifecycle_identity import Issuer
from tests.integration.backend.test_credential_connections import observe_owned

from ai_support.contracts import canonical_json
from ai_support.deployment_control.installation_domain_profiles import domain_profile


class TLSDatabaseFixture(DatabaseFixture):
    """Opt-in real PostgreSQL TLS; base fixture defaults stay unchanged."""

    def __init__(self, *, bindings=None, owner=None, migrate_schemas=True):
        super().__init__(migrate_schemas=migrate_schemas)
        if owner is not None:
            assert (
                owner.startswith("aep-foundation-")
                and owner.removeprefix("aep-foundation-").isalnum()
            )
            self.owner = owner
        self.selected_bindings = copy.deepcopy(bindings)
        self.ca_file = self.server_certificate = self.server_key = None
        self.target = None
        self._closed_observed = False

    def domain_binding(self, domain, prefix):
        if self.selected_bindings is None:
            return super().domain_binding(domain, prefix)
        return copy.deepcopy(self.selected_bindings[domain.removesuffix("_db")])

    def server_arguments(self):
        inputs = self.directory / "tls-inputs"
        inputs.mkdir(mode=0o700)
        issuer = Issuer(inputs)
        cert, key, _pem, _der = issuer.issue(server=True)
        self.ca_file = issuer.path
        self.server_certificate = inputs / "server.crt"
        self.server_key = inputs / "server.key"
        cert.rename(self.server_certificate)
        key.rename(self.server_key)
        protected_file(
            inputs / "pg_hba.conf",
            b"local all all trust\nhostssl all all all scram-sha-256\nhostnossl all all all reject\n",
        )
        # Setup before product requests; Docker's entrypoint still owns initdb.
        script = """install -d -m 0700 -o postgres -g postgres /run/aep-fixture-tls
for name in server.crt server.key pg_hba.conf; do
  install -m 0600 -o postgres -g postgres /fixture-tls/$name /run/aep-fixture-tls/$name
done
exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/run/aep-fixture-tls/server.crt -c ssl_key_file=/run/aep-fixture-tls/server.key -c hba_file=/run/aep-fixture-tls/pg_hba.conf -c password_encryption=scram-sha-256
"""
        return (
            (
                "--mount",
                "type=bind,source=" + str(inputs) + ",target=/fixture-tls,readonly",
                "--entrypoint",
                "/bin/sh",
            ),
            ("-ec", script),
        )

    def connection_parameters(self, parameters):
        self.target = {
            "hostname": "localhost",
            "port": int(parameters["port"]),
            "ca_sha256": digest(self.ca_file.read_bytes()),
        }
        return {
            **parameters,
            "host": "localhost",
            "sslmode": "verify-full",
            "sslrootcert": str(self.ca_file),
            "sslcertmode": "disable",
            "sslnegotiation": "postgres",
            "gssencmode": "disable",
            "require_auth": "scram-sha-256",
            "channel_binding": "require",
            "load_balance_hosts": "disable",
        }

    def _start(self):
        result = super()._start()
        import psycopg

        with psycopg.connect(self.admin_url) as connection:
            # Independent test observation of another role's blocked SQL child;
            # application runtime and migration roles receive no extra access.
            connection.execute("GRANT pg_read_all_stats TO aep_fixture_observer")
            tls = connection.execute(
                "SELECT ssl,version,bits FROM pg_stat_ssl WHERE pid=pg_backend_pid()"
            ).fetchone()
            assert tls[0] is True and tls[1] in {"TLSv1.2", "TLSv1.3"} and tls[2] >= 128
            roles = [
                row[kind + "_role"]
                for row in self.bindings.values()
                for kind in ("runtime", "migration")
            ]
            count = connection.execute(
                "SELECT count(*) FROM pg_authid WHERE rolname=ANY(%s) AND rolpassword LIKE 'SCRAM-SHA-256$%%'",
                (roles,),
            ).fetchone()[0]
            assert count == 6
        observe_owned(
            "database-tls-created",
            **self.resource_identity(),
            target=self.target,
            protocol=tls[1],
            password_authentication="SCRAM-SHA-256",
        )
        return result

    def resource_identity(self):
        container, volumes = self.container_id, list(self.volume_ids)
        ports = [] if self.target is None else [self.target["port"]]
        directory = str(self.directory) if hasattr(self, "directory") else None
        if container is None and self.temporary is not None:
            found = docker(
                "container",
                "ls",
                "--all",
                "--no-trunc",
                "--filter",
                "label=aep.foundation.owner=" + self.owner,
                "--format",
                "{{.ID}}",
            ).stdout.splitlines()
            assert len(found) <= 1, "Ambiguous owned database fixture"
            if found:
                container = found[0]
                mounts = json.loads(
                    docker("inspect", "--format", "{{json .Mounts}}", container).stdout
                )
                volumes = [row["Name"] for row in mounts if row["Type"] == "volume"]
                bound = json.loads(
                    docker(
                        "inspect",
                        "--format",
                        '{{json (index .NetworkSettings.Ports "5432/tcp")}}',
                        container,
                    ).stdout
                )
                ports = [
                    int(row["HostPort"]) for row in bound or [] if row["HostIp"] == "127.0.0.1"
                ]
        return dict(
            owner=self.owner, container=container, volumes=volumes, directory=directory, ports=ports
        )

    def close(self):
        if self._closed_observed:
            return
        failures = []
        try:
            before = self.resource_identity()
        except BaseException as error:
            failures.append(error)
            before = dict(
                owner=self.owner,
                container=self.container_id,
                volumes=list(self.volume_ids),
                directory=str(self.directory) if hasattr(self, "directory") else None,
                ports=[] if self.target is None else [self.target["port"]],
            )
        try:
            observe_owned("database-before-close", **before)
        except BaseException as error:
            failures.append(error)
        try:
            super().close()
        except BaseException as error:
            failures.append(error)
        else:
            try:
                assert not docker(
                    "container",
                    "ls",
                    "--all",
                    "--no-trunc",
                    "--filter",
                    "label=aep.foundation.owner=" + self.owner,
                    "--format",
                    "{{.ID}}",
                ).stdout.strip()
                for volume in before["volumes"]:
                    assert not docker(
                        "volume", "ls", "--filter", "name=^" + volume + "$", "--format", "{{.Name}}"
                    ).stdout.strip()
                assert before["directory"] is None or not Path(before["directory"]).exists()
                observe_owned("database-absent", **before)
                self._closed_observed = True
            except BaseException as error:
                failures.append(error)
        if failures:
            raise BaseExceptionGroup("Owned TLS database cleanup observation failed", failures)


class OriginalDatabaseFixture:
    def __init__(self, journal, database, application_wheel, *, domain="application_db"):
        self.profile = domain_profile(domain)
        self.journal, self.database = journal, database
        self.binding = json.loads(journal.profile)["spec"]["domain_databases"][self.profile.key]
        assert database.bindings[self.profile.key] == self.binding
        self.authority = {
            "format": self.profile.format("database-authority"),
            **self.profile.extra_fields,
            "original_authority_sha256": digest(canonical_json(journal.authority)),
            "journal_authority_sha256": digest(canonical_json(journal.journal_authority)),
            "identity": journal.identity,
            "operation_id": str(uuid.uuid4()),
            "profile_sha256": digest(journal.profile),
            "binding_sha256": digest(canonical_json(self.binding)),
            "target": copy.deepcopy(database.target),
        }
        self.witness_key = (
            journal.witness_peer.binding.namespace
            + "/"
            + self.profile.witness_namespace("database")
            + "/"
            + journal.identity_hash
        )
        self.schema_witness_key = (
            journal.witness_peer.binding.namespace
            + "/"
            + self.profile.witness_namespace("schema")
            + "/"
            + journal.identity_hash
        )
        from ai_support.migration_artifacts import produce_migration_artifact

        self.migration_manifest = produce_migration_artifact(
            application_wheel, "wheel:aep-python", domain
        )

    @property
    def schema_authority(self):
        from tests.fixtures.installation_schema import schema_authority

        return schema_authority(
            self.authority, digest(self.journal.original.raw_manifest), self.migration_manifest
        )

    def provision(self, name="host-one", *, authority=None, password=None):
        root = self.journal.provision(name)
        protected_file(
            root / self.profile.file("database-authority"),
            canonical_json(self.authority if authority is None else authority),
        )
        protected_file(root / self.profile.file("database-ca"), self.database.ca_file.read_bytes())
        secret = self.database.credential_files[self.binding["migration_secret_ref"]].read_bytes()
        protected_file(
            root / self.profile.file("database-password"), secret if password is None else password
        )
        protected_file(
            root / self.profile.file("schema-authority"), canonical_json(self.schema_authority)
        )
        assert len(list(root.iterdir())) == 8
        return root

    def arguments(self, root, **changes):
        return self.journal.arguments(root, domain=self.profile.domain, **changes)

    def versions(self):
        return versions(self.journal.witness_peer, self.witness_key)

    def schema_versions(self):
        return versions(self.journal.witness_peer, self.schema_witness_key)

    def rows(self):
        if self.schema_absent():
            raise AssertionError("Schema is absent; empty rows are not a schema observation")
        return {
            table: self.database.observe(
                "SELECT row_to_json(t)::text FROM aep."
                + table
                + " t WHERE deployment_id=%s AND environment_id=%s ORDER BY row_to_json(t)::text",
                self.journal.scope.key(),
            )
            for table in (
                "local_platforms",
                "local_journal_pins",
                "local_operators",
                "local_enrollments",
                "local_audit",
                "local_outbox",
            )
        }

    def schema_absent(self):
        return (
            self.database.observe(
                "SELECT 1 FROM pg_namespace WHERE nspname='aep'", domain=self.profile.domain
            )
            == []
        )

    def expected_origin(self, locator):
        return {
            "format": self.profile.format("database-origin"),
            **self.profile.extra_fields,
            "original_authority_sha256": self.authority["original_authority_sha256"],
            "journal_authority_sha256": self.authority["journal_authority_sha256"],
            "database_authority_sha256": digest(canonical_json(self.authority)),
            "identity": self.journal.identity,
            "operation_id": self.authority["operation_id"],
            "profile_sha256": self.authority["profile_sha256"],
            "binding_sha256": self.authority["binding_sha256"],
            "target": self.authority["target"],
            "original_target": self.journal.authority["target"],
            "installation": locator,
        }


@contextmanager
def original_database_fixture(
    tmp_path,
    objects,
    monkeypatch,
    record_property,
    verifier,
    *,
    application_wheel,
    local_enrollment=False,
    mcp_review=False,
    native_review=False,
    domain="application_db",
):
    with (
        journal_fixture(
            tmp_path,
            objects,
            monkeypatch,
            record_property,
            verifier,
            application_wheel=application_wheel,
            local_enrollment=local_enrollment,
            mcp_review=mcp_review,
            native_review=native_review,
        ) as journal,
        TLSDatabaseFixture(
            bindings=json.loads(journal.profile)["spec"]["domain_databases"],
            migrate_schemas=False,
        ) as database,
    ):
        trial = OriginalDatabaseFixture(journal, database, application_wheel, domain=domain)
        assert trial.schema_absent()
        yield trial


@contextmanager
def observed_database_children(monkeypatch):
    """Forward actual child launch unchanged and record only process identities."""
    import os
    import subprocess
    import sys
    import threading

    original, children, lock = subprocess.Popen, [], threading.Lock()
    database_module = "ai_support.deployment_control.installation_database_child"
    runtime_module = "ai_support.deployment_control.runtime_database_child"
    operator_module = "ai_support.local_operators.transaction_child"
    from ai_support.deployment_control.installation_schema_bootstrap import BOOTSTRAP

    def launch(*args, **kwargs):
        child = original(*args, **kwargs)
        argv = args[0] if args else kwargs.get("args", ())
        schema = type(argv) in (list, tuple) and BOOTSTRAP in argv
        module = (
            operator_module
            if operator_module in argv
            else runtime_module
            if runtime_module in argv
            else database_module
        )
        if type(argv) in (list, tuple) and (module in argv or schema):
            directory = str(kwargs["cwd"])
            with lock:
                children.append((child, directory))
            if schema:
                assert len(argv) == 8 and argv[:6] == [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    "-c",
                    BOOTSTRAP,
                ]
            else:
                assert len(argv) == (8 if module == operator_module else 7)
                assert argv[:5] == [sys.executable, "-I", "-B", "-m", module]
            observe_owned(
                "database-child-created",
                pid=child.pid,
                executable=argv[0],
                module="ai_support.deployment_control.installation_schema_child"
                if schema
                else module,
                isolated=True,
                cwd=directory,
            )
            observe_owned("database-credential-directory-created", directory=directory)
        return child

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "Popen", launch)
        try:
            yield children
        finally:
            failures = []
            for child, directory in children:
                if child.poll() is None:
                    failures.append(child.pid)
                    child.kill()
                    child.wait(timeout=5)
                try:
                    os.kill(child.pid, 0)
                except ProcessLookupError:
                    observe_owned("database-child-absent", pid=child.pid)
                else:
                    failures.append(child.pid)
                if Path(directory).exists():
                    failures.append(child.pid)
                else:
                    observe_owned("database-credential-directory-absent", directory=directory)
            assert not failures, "SQL owner left a live child"


def synthetic_payload(database, *, domain="application_db"):
    """Declared SQL-only predecessor; never accepted as full producer evidence."""
    identity = dict(
        deployment_id=uuid.uuid4().hex,
        environment_id=uuid.uuid4().hex,
        recovery_generation=uuid.uuid4().hex,
    )
    profile = "a" * 64
    pin = dict(
        format="aep.local-journal-initialization.v1",
        identity=identity,
        initialization_id=uuid.uuid4().hex,
        profile_sha256=profile,
        service_binding_id="fixture-journal",
        endpoint="https://localhost:443",
        region="fixture-region",
        bucket="fixture-bucket",
        key_prefix="fixture",
        head_key="fixture/head",
    )
    target = dict(
        api_origin="https://localhost:443",
        ca_sha256="b" * 64,
        cluster_namespace=dict(name="kube-system", uid=str(uuid.uuid4())),
        control_namespace=dict(name="aep-control", uid=str(uuid.uuid4())),
    )
    locator = dict(
        format="aep.local-journal-installation.v1",
        identity=identity,
        kubernetes_api_origin=target["api_origin"],
        namespace="aep-control",
        pin_uid=str(uuid.uuid4()),
        pin_sha256=digest(canonical_json(pin)),
        genesis_head=dict(
            key="fixture/head", version_id="synthetic-version", sha256="c" * 64, **{"bytes": 2}
        ),
    )
    selected = domain_profile(domain)
    binding = copy.deepcopy(database.bindings[selected.key])
    database_target = copy.deepcopy(database.target)
    origin = dict(
        format=selected.format("database-origin"),
        **selected.extra_fields,
        original_authority_sha256="d" * 64,
        journal_authority_sha256="e" * 64,
        database_authority_sha256="f" * 64,
        identity=identity,
        operation_id=str(uuid.uuid4()),
        profile_sha256=profile,
        binding_sha256=digest(canonical_json(binding)),
        target=database_target,
        original_target=target,
        installation=locator,
    )
    from tests.fixtures.installation_schema import synthetic_projection

    return dict(
        binding=binding,
        target=database_target,
        origin=origin,
        pin_record=dict(pin=pin, installation=locator),
        schema=synthetic_projection(origin),
    )


class CommitReplyProxy:
    """Declared wire fault: discard COMMIT after one fixed transaction's writes.

    Both TLS legs use the same synthetic certificate, preserving SCRAM channel
    binding. Original auth and SQL frames are forwarded, never recorded or changed.
    This proxy is not used to qualify ordinary direct transport.
    """

    def __init__(self, database, *, operation="anchor"):
        import socket
        import ssl
        import threading

        assert operation in {
            "anchor",
            "schema",
            "domain_anchor",
            "domain_schema",
            "factor_stage",
            "disclosure_claim",
            "journal_reserve",
            "journal_settle",
            "extension_admit",
            "extension_settle",
            "extension_release",
            "qualification_admit",
            "qualification_settle",
            "qualification_release",
        }
        self.transaction_markers = {
            "anchor": (b"INSERT INTO AEP.LOCAL_PLATFORMS", b"INSERT INTO AEP.LOCAL_JOURNAL_PINS"),
            "domain_anchor": (b"INSERT INTO AEP.DOMAIN_INSTALLATION_ORIGINALS",),
            "domain_schema": (
                b"INSERT INTO AEP.DOMAIN_MIGRATION_CHECKSUMS",
                b"INSERT INTO AEP.DOMAIN_SCHEMA_ORIGIN",
            ),
            "schema": (
                b"INSERT INTO AEP.APPLICATION_MIGRATION_CHECKSUMS",
                b"INSERT INTO AEP.APPLICATION_SCHEMA_ORIGIN",
            ),
            "factor_stage": (b"UPDATE AEP.LOCAL_ENROLLMENTS SET STATE='UNKNOWN'",),
            "disclosure_claim": (b"UPDATE AEP.LOCAL_ENROLLMENTS SET DISCLOSURE_CLAIMED=TRUE",),
            "journal_reserve": (b"INSERT INTO AEP.LOCAL_JOURNAL_OPERATIONS",),
            "journal_settle": (b"UPDATE AEP.LOCAL_JOURNAL_OPERATIONS SET STATE='VERIFIED'",),
            "extension_admit": (b"INSERT INTO AEP.EXTENSION_VALIDATION_CLAIMS",),
            "extension_settle": (b"INSERT INTO AEP.EXTENSION_VALIDATION_OBSERVATIONS",),
            "extension_release": (b"UPDATE AEP.EXTENSION_UPLOAD_ATTEMPTS SET RELEASED=TRUE",),
            "qualification_admit": (b"INSERT INTO AEP.EXTENSION_QUALIFICATION_CLAIMS",),
            "qualification_settle": (b"INSERT INTO AEP.EXTENSION_QUALIFICATION_OBSERVATIONS",),
            "qualification_release": (
                b"FROM AEP.EXTENSION_QUALIFICATION_CLAIMS",
                b"UPDATE AEP.EXTENSION_UPLOAD_ATTEMPTS SET RELEASED=TRUE",
            ),
        }[operation]
        self.database = database
        self.stop, self.committed = threading.Event(), threading.Event()
        self.lock = threading.Lock()
        self.sockets, self.threads, self.errors = [], [], []
        self.dropped = 0
        self.matched_commits = 0
        self.client_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.client_context.load_cert_chain(database.server_certificate, database.server_key)
        self.server_context = ssl.create_default_context(cafile=str(database.ca_file))
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.listener.bind(("127.0.0.1", 0))
            self.listener.listen(16)
            self.listener.settimeout(0.2)
            self.port = self.listener.getsockname()[1]
            self.thread = threading.Thread(target=self._accept, name="database-wire-listener")
            self.thread.start()
            observe_owned("database-proxy-created", ports=[self.port], thread=self.thread.ident)
        except BaseException:
            self.stop.set()
            self.listener.close()
            if hasattr(self, "thread") and self.thread.ident is not None:
                self.thread.join(5)
                assert not self.thread.is_alive()
            raise

    @staticmethod
    def _read(stream, length):
        raw = bytearray()
        while len(raw) < length:
            part = stream.recv(length - len(raw))
            if not part:
                raise EOFError
            raw.extend(part)
        return bytes(raw)

    def _accept(self):
        import threading

        while not self.stop.is_set():
            try:
                client, _ = self.listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            client.settimeout(12)
            worker = threading.Thread(
                target=self._connection, args=(client,), name="database-wire-connection"
            )
            with self.lock:
                if self.stop.is_set():
                    client.close()
                    return
                self.sockets.append(client)
                self.threads.append(worker)
                worker.start()

    def _keep(self, stream):
        with self.lock:
            if self.stop.is_set():
                stream.close()
                raise OSError("Owned proxy is closing")
            self.sockets.append(stream)
        return stream

    def _connection(self, raw_client):
        import socket
        import struct
        import threading

        owned, forward = [raw_client], None
        connection_stop = threading.Event()
        try:
            request = self._read(raw_client, 8)
            assert request == struct.pack("!II", 8, 80877103)
            raw_client.sendall(b"S")
            client = self.client_context.wrap_socket(
                raw_client, server_side=True, do_handshake_on_connect=False
            )
            owned.append(client)
            self._keep(client)
            client.do_handshake()
            upstream = socket.create_connection(
                ("127.0.0.1", self.database.target["port"]), timeout=5
            )
            owned.append(upstream)
            self._keep(upstream)
            upstream.sendall(request)
            assert self._read(upstream, 1) == b"S"
            server = self.server_context.wrap_socket(
                upstream, server_hostname="localhost", do_handshake_on_connect=False
            )
            owned.append(server)
            self._keep(server)
            server.do_handshake()
            client.settimeout(12)
            server.settimeout(12)
            length = self._read(client, 4)
            size = struct.unpack("!I", length)[0]
            assert 8 <= size <= 65536
            server.sendall(length + self._read(client, size - 4))
            matched = set()

            def front():
                try:
                    while not self.stop.is_set() and not connection_stop.is_set():
                        kind = self._read(client, 1)
                        header = self._read(client, 4)
                        size = struct.unpack("!I", header)[0]
                        assert 4 <= size <= 131072
                        body = self._read(client, size - 4)
                        if kind == b"Q":
                            statement = body.split(b"\0", 1)[0]
                        elif kind == b"P":
                            statement = body.split(b"\0", 2)[1]
                        else:
                            statement = b""
                        normalized = statement.upper()
                        for marker in self.transaction_markers:
                            if marker in normalized:
                                matched.add(marker)
                        server.sendall(kind + header + body)
                except (OSError, EOFError):
                    pass
                except BaseException as error:
                    self.errors.append(type(error).__name__)
                finally:
                    with suppress(OSError):
                        socket.socket.shutdown(server, socket.SHUT_RDWR)

            forward = threading.Thread(target=front, name="database-wire-frontend")
            with self.lock:
                self.threads.append(forward)
                forward.start()
            while not self.stop.is_set():
                kind = self._read(server, 1)
                header = self._read(server, 4)
                size = struct.unpack("!I", header)[0]
                assert 4 <= size <= 131072
                body = self._read(server, size - 4)
                if (
                    kind == b"C"
                    and body == b"COMMIT\0"
                    and len(matched) == len(self.transaction_markers)
                ):
                    with self.lock:
                        self.matched_commits += 1
                        discard = self.dropped == 0
                        if discard:
                            self.dropped += 1
                    self.committed.set()
                    if discard:
                        break
                client.sendall(kind + header + body)
        except (OSError, EOFError):
            pass
        except BaseException as error:
            self.errors.append(type(error).__name__)
        finally:
            connection_stop.set()
            for stream in reversed(owned):
                with suppress(OSError):
                    # Wake readers without clearing a TLS object another thread
                    # still owns. Close the wrappers only after that owner joins.
                    socket.socket.shutdown(stream, socket.SHUT_RDWR)
            if forward is not None:
                forward.join(5)
                if forward.is_alive():
                    self.errors.append("UnjoinedForwarder")
                    forward.join()
            for stream in reversed(owned):
                stream.close()

    def close(self):
        import socket

        self.stop.set()
        self.listener.close()
        with self.lock:
            streams = list(self.sockets)
        for stream in streams:
            with suppress(OSError):
                socket.socket.shutdown(stream, socket.SHUT_RDWR)
        self.thread.join(5)
        if self.thread.is_alive():
            self.errors.append("UnjoinedListener")
            self.thread.join()
        with self.lock:
            workers = list(self.threads)
        for worker in workers:
            worker.join(5)
            if worker.is_alive():
                self.errors.append("UnjoinedConnection")
                worker.join()
        with self.lock:
            streams = list(self.sockets)
            workers = list(self.threads)
        for stream in streams:
            stream.close()
        assert not self.thread.is_alive() and all(not t.is_alive() for t in workers)
        assert not self.errors, "Database wire fixture failed"
        observe_owned("database-proxy-absent", ports=[self.port], threads_alive=[])

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
