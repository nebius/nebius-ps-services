"""Owned local TLS/WSS, real credential command and SQL fixture; no real Kubernetes.

Declared setup maps the Pod's fixed private mount to an owned 0700 local directory
and its fixed UID/GID to the test process. The actual filesystem credential owner
creates and verifies keys/CSRs/chains; the responder never manufactures success.
The fixture issuer signs the public CSR. These are controlled fixture boundaries.
"""

import asyncio
import copy
import hmac
import importlib
import json
import os
import secrets
import ssl
import tempfile
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography import x509
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.fixtures.foundation import DatabaseFixture
from tests.fixtures.lifecycle_identity import Issuer, protected
from tests.unit import test_kubernetes_ownership as installer_objects
from tests.unit import test_kubernetes_worker_ownership as worker_objects
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_kubernetes_worker_enrollment import mount_spec
from tests.unit.test_worker_credential_contract import issue, pem
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from ai_support.contracts import canonical_json
from ai_support.db.migration_inventory import application_inventory
from ai_support.deployment_control import (
    current_worker_credential_contract as contract,
)
from ai_support.deployment_control import (
    kubernetes_worker_enrollment as enrollment,
)
from ai_support.deployment_control import (
    registry,
)
from ai_support.deployment_control import (
    worker_registration as registrar,
)
from ai_support.deployment_control import (
    worker_registration_migration as migration,
)
from ai_support.deployment_control.worker_credentials import CredentialCommandError, _Command
from ai_support.login_credentials import KubernetesRuntime


def evidence(value):
    directory = os.environ.get("AEP_CASE_EVIDENCE")
    if directory:
        with (Path(directory) / "resources.jsonl").open("a") as output:
            output.write(json.dumps(value, sort_keys=True) + "\n")


@pytest.fixture(scope="module")
def database():
    resource = DatabaseFixture()
    evidence({"kind": "database_planned", "owner": resource.owner})
    try:
        # This fixture's original assertions describe M66. Use the existing
        # historical-cohort setup pattern, then remove its adapter before trials.
        def historical(connection, ledger, binding):
            for unit in application_inventory()[:66]:
                module, name = unit.entrypoint.split(":")
                getattr(importlib.import_module(module), name)(
                    connection, ledger, binding["runtime_role"]
                )
            assert connection.execute(
                sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
            ).fetchall() == [(version,) for version in range(1, 67)]

        with pytest.MonkeyPatch.context() as setup:
            setup.setattr(
                importlib.import_module("ai_support.db.migrate"), "migrate_application", historical
            )
            resource.__enter__()
        evidence(
            {
                "kind": "database",
                "owner": resource.owner,
                "container_id": resource.container_id,
                "volume_ids": resource.volume_ids,
                "directory": str(resource.directory),
                "current_migration": 66,
            }
        )
        authority = Issuer(resource.directory)
        resource.case_predecessor = []
        for revoked in (False, True):
            certificate = authority.issue()
            value = {
                "command_id": uuid.uuid4().hex,
                "registration_id": uuid.uuid4().hex,
                "expected_revision": 0,
                "deployment_id": "predecessor",
                "environment_id": "fixture",
                "service_role": "lifecycle-jobs",
                "instance_id": "existing",
                "expires_at": (datetime.now(UTC) + timedelta(minutes=5)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            }
            registry.operate(
                resource.bindings["application"],
                resource.migration_urls["application_db"],
                "register",
                canonical_json(value),
                certificate[2],
            )
            if revoked:
                request = {
                    name: value[name]
                    for name in ("registration_id", "deployment_id", "environment_id")
                }
                request.update(command_id=uuid.uuid4().hex, expected_revision=1)
                registry.operate(
                    resource.bindings["application"],
                    resource.migration_urls["application_db"],
                    "revoke",
                    canonical_json(request),
                )
            resource.case_predecessor.append(value["registration_id"])
        original_rows = resource.observe(
            "SELECT * FROM aep.lifecycle_registrations ORDER BY registration_id"
        )
        with resource.connect() as connection:
            assert connection.execute(
                "SELECT max(version) FROM aep.application_migrations"
            ).fetchone() == (66,)
            connection.execute("SET LOCAL search_path=pg_catalog")
            migration.verify_schema(connection, resource.bindings["application"]["runtime_role"])
            assert connection.execute(
                "SELECT max(version) FROM aep.application_migrations"
            ).fetchone() == (66,)
            connection.execute("SELECT set_config('aep.tenant_id','tenant-one',true)")
            connection.execute("SELECT set_config('aep.project_id','project-one',true)")
            connection.execute(
                "INSERT INTO aep.tenants VALUES ('tenant-one','tenant-one','Case fixture',0)"
            )
            record = {
                "tenant_id": "tenant-one",
                "application_project_id": "project-one",
                "display_name": "Case worker fixture",
                "status": "provisioning",
                "revision": 1,
                "authorization_revision": 1,
                "creation_receipt_id": "fixture-receipt",
                "execution_binding_id": None,
                "blocking_codes": [],
            }
            connection.execute(
                "INSERT INTO aep.access_projects VALUES (%s,%s,%s)",
                ("tenant-one", "project-one", Jsonb(record)),
            )
        assert (
            resource.observe("SELECT * FROM aep.lifecycle_registrations ORDER BY registration_id")
            == original_rows
        )
        yield resource
    finally:
        resource.close()
        evidence(
            {
                "kind": "database_closed",
                "owner": resource.owner,
                "directory_absent": not resource.directory.exists() if resource.directory else True,
            }
        )


class ControlledWorker:
    def __init__(self, directory, database, overrides=None):
        self.directory, self.database = directory, database
        self.expected = worker_objects.expectations(datetime.now(UTC))
        identity = uuid.uuid4().hex
        self.expected.update(command_id="command-" + identity, registration_id="worker-" + identity)
        self.expected.update(overrides or {})
        self.objects = worker_objects.api_objects(self.expected)
        for name in ("deployment", "replica_set", "pod"):
            spec = self.objects[name]["spec"]
            if name != "pod":
                spec = spec["template"]["spec"]
            fixed = mount_spec()
            fixed["containers"][0]["volumeMounts"][1]["subPath"] = "issuer.pem"
            fixed["containers"][0]["image"] = self.expected["pod"]["image"]
            spec.update(fixed)
        self.installer = installer_objects.expectations(datetime.now(UTC))
        for name in ("deployment_id", "environment_id", "cluster_binding"):
            self.installer[name] = self.expected[name]
        self.installer["workload_namespace"] = copy.deepcopy(self.expected["namespace"])
        self.installer_objects = installer_objects.api_objects(self.installer)
        self.worker_file = protected(directory / "worker.json", canonical_json(self.expected))
        self.installer_file = protected(
            directory / "installer.json", canonical_json(self.installer)
        )
        self.recovery_file = protected(
            directory / "recovery.json",
            canonical_json({"recovery_generation": self.expected["recovery_generation"]}),
        )
        self.token = secrets.token_urlsafe(32)
        self.token_file = protected(directory / "token", self.token.encode())
        ca, key = certificate_material()
        self.ca_file = protected(directory / "server.pem", ca)
        self.key_file = protected(directory / "server.key", key)
        self.issuer = Issuer(directory)
        self.private = directory / "private"
        self.exec_operations = []
        self.requests = []
        self.lease_reads = 0
        self.behavior = "success"
        self.installer_delay = 0
        self.installer_delays = 0
        self.lease_duration = 10
        self.after_install = None  # Fixture-side fault scheduling, never passed to product.
        self.server = None
        self.closed = False

    async def request(self, connection, request):
        path = urlsplit(request.path).path
        if not hmac.compare_digest(
            request.headers.get("Authorization", ""), "Bearer " + self.token
        ):
            return connection.respond(401, "denied")
        self.requests.append(path)
        if path.endswith("/exec"):
            query = parse_qs(urlsplit(request.path).query)
            assert query == {
                "container": ["worker"],
                "stdin": ["true"],
                "stdout": ["true"],
                "stderr": ["true"],
                "tty": ["false"],
                "command": [
                    contract.PYTHON_EXECUTABLE,
                    "-I",
                    "-B",
                    "-m",
                    contract.MODULE,
                    query["command"][-1],
                ],
            }
            assert query["command"][-1] in {"prepare", "install"}
            return None
        assert not urlsplit(request.path).query
        if "/leases/" in path:
            self.lease_reads += 1
            document = copy.deepcopy(self.installer_objects["lease"])
            document["spec"]["renewTime"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            document["spec"]["leaseDurationSeconds"] = self.lease_duration
            document["metadata"]["resourceVersion"] = "opaque-" + str(self.lease_reads)
        elif path.endswith("/coordination") or "/jobs/" in path or path.endswith("/lifecycle-pod"):
            if self.installer_delay and self.installer_delays < 3:
                self.installer_delays += 1
                await asyncio.sleep(self.installer_delay)
            document = installer_objects.response_object(
                path, self.installer_objects, self.lease_reads
            )
        else:
            allowed = {
                "/api/v1/namespaces/control",
                "/apis/apps/v1/namespaces/control/deployments/workers-build-one",
                "/apis/apps/v1/namespaces/control/replicasets/workers-build-one-abcd",
                "/api/v1/namespaces/control/pods/workers-build-one-abcd-1234",
            }
            assert path in allowed
            document = worker_objects.response_object(path, self.objects)
        response = connection.respond(200, json.dumps(document))
        del response.headers["Content-Type"]
        response.headers["Content-Type"] = "application/json"
        return response

    async def handler(self, connection):
        try:
            data = bytearray()
            async with asyncio.timeout(5):
                while True:
                    frame = await connection.recv()
                    assert type(frame) is bytes and len(frame) <= 16385
                    if frame == bytes([255, 0]):
                        break
                    assert frame and frame[0] == 0
                    data.extend(frame[1:])
                    assert len(data) <= contract.MAX_REQUEST_BYTES
            request = contract.parse_request(bytes(data))
            assert (
                request.operation
                == parse_qs(urlsplit(connection.request.path).query)["command"][-1]
            )
            self.exec_operations.append(request.operation)
            # Observations must occur with no registrar transaction still open.
            assert self.database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE usename=%s AND xact_start IS NOT NULL",
                (self.database.bindings["application"]["migration_role"],),
            ) == [(0,)]
            command = _Command(
                self.private,
                self.issuer.path,
                self.expected["pod"]["uid"],
                os.geteuid(),
                os.getegid(),
                trust_uid=os.geteuid(),
            )
            try:
                output = command.execute(request)
            except CredentialCommandError:
                await connection.send(b"\x03" + canonical_json({"status": "Failure"}))
                await connection.close()
                return
            if request.operation == "install":
                if self.after_install is not None:
                    self.after_install()
                if self.behavior == "replacement":
                    self.objects["pod"]["metadata"]["uid"] = "replaced-pod"
                if self.behavior == "unknown":
                    await connection.close(code=1001)
                    return
            await connection.send(b"\x01" + output)
            await connection.send(b"\x03" + canonical_json({"status": "Success"}))
            await connection.close()
        except ConnectionClosed:
            return

    @asynccontextmanager
    async def running(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.ca_file, self.key_file)
        try:
            async with serve(
                self.handler,
                "127.0.0.1",
                0,
                ssl=context,
                process_request=self.request,
                subprotocols=[enrollment.SUBPROTOCOL],
                compression=None,
                open_timeout=5,
                close_timeout=1,
                ping_interval=None,
                max_size=16385,
                max_queue=4,
                logger=enrollment._quiet_logger(),
            ) as server:
                self.server = server
                origin = "https://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
                self.worker_runtime = KubernetesRuntime(
                    origin, "control", self.ca_file, self.token_file
                )
                self.installer_runtime = KubernetesRuntime(
                    origin, "coordination", self.ca_file, self.token_file
                )
                yield self
        finally:
            if self.server is not None:
                self.server.close()
                await self.server.wait_closed()
                assert not self.server.handlers and not self.server.sockets
            self.closed = True

    async def prepare(self):
        self.csr_file = self.directory / "public.csr"
        result = await registrar.prepare(
            self.worker_runtime, self.worker_file, self.issuer.path, self.csr_file
        )
        self.approve(self.csr_file)
        return result

    def approve(self, csr_file):
        """Declared fixture issuer signs the product's public CSR, outside the product."""
        csr = x509.load_pem_x509_csr(csr_file.read_bytes())
        self.certificate = issue(csr, (self.issuer.key, self.issuer.certificate))
        self.chain_file = protected(
            self.directory / "approved.pem", pem(self.certificate) + self.issuer.path.read_bytes()
        )

    def arguments(self):
        return dict(
            binding=self.database.bindings["application"],
            url=self.database.migration_urls["application_db"],
            worker_runtime=self.worker_runtime,
            installer_runtime=self.installer_runtime,
            worker_inputs_file=self.worker_file,
            installer_inputs_file=self.installer_file,
            issuer_trust_file=self.issuer.path,
            certificate_chain_file=self.chain_file,
            recovery_generation_file=self.recovery_file,
        )

    async def register(self):
        return await registrar.register(**self.arguments())

    def counts(self):
        return tuple(
            self.database.observe(
                "SELECT count(*) FROM aep." + table + " WHERE registration_id=%s",
                (self.expected["registration_id"],),
            )[0][0]
            for table in (
                "lifecycle_registrations",
                "case_worker_bindings",
                "lifecycle_operator_receipts",
            )
        )


@pytest.fixture
def protocol(database):
    with tempfile.TemporaryDirectory(prefix="aep-case-worker-") as directory:
        path = Path(directory)
        path.chmod(0o700)
        value = ControlledWorker(path, database)
        evidence({"kind": "protocol", "directory": str(path)})
        try:
            yield value
        finally:
            assert value.server is None or value.closed
    evidence({"kind": "protocol_closed", "directory": str(path), "absent": not path.exists()})
