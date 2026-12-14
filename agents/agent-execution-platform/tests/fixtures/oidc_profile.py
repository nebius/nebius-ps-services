"""Coordinator-owned real DNS/TLS OIDC oracle; no external IdP qualification.

SETUP: exact owned internal+isolated Docker bridge, pinned dependency image,
private CA/certifi mount, PostgreSQL provisioning/migrations and identity seeds.
Seeded active profiles are preconditions, never OIDC-03 activation evidence.
WORKFLOW: create_app(oidc_http=None, resolve_host=None), actual HTTPS login and
callback, production DNS/public-address checks, pinned TLS, token and JWKS.
OBSERVERS: authoritative DNS/TCP/TLS/request counters and independent read-only
SQL. Close wrappers only record and forward/await original calls. No observer
changes a profile, resolves a name, supplies a product result or completes work.
RECOVERY: none inside a trial. Any failure ends that trial; cleanup is not proof.

The host runs pytest; Linux containers run product and fixture roles. No host
service, published port, host network, Docker socket, proxy, external resolver,
fake resolver/transport, private-IP exemption or TLS disabling is available.
Docker's isolated gateway mode removes the bridge host address. This is network
isolation under a trusted Docker daemon, not resistance to a privileged host.
See https://docs.docker.com/engine/network/port-publishing/#gateway-modes .

Required image is prepared by the coordinator from frozen dependencies BEFORE
runtime entry. This fixture never builds, pulls or installs. Its exact local
sha256 ID and certifi path are preflight inputs, not mutable tags. No prerequisite
failure, missing case, skipped case or teardown failure can yield PASS.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib
import importlib.util
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import socketserver
import ssl
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PROJECT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "aep_oidc_foundation", PROJECT / "tests/fixtures/foundation.py"
)
assert SPEC and SPEC.loader
foundation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(foundation)
POSTGRES_IMAGE = foundation.POSTGRES_IMAGE
LABEL = "aep.oidc.owner"
CASE_IDS = (
    "approved-login",
    "public-pinning",
    "dns-rebinding",
    "fresh-private-dns",
    "private-address",
    "link-local-address",
    "reserved-address",
    "wrong-tls-identity",
    "redirect-discovery",
    "redirect-token",
    "redirect-jwks",
    "whole-deadline",
    "response-256k",
    "response-over-256k",
    "jwks-32",
    "jwks-33",
    "unknown-key-burst",
    "approved-rotation",
    "path-substitution",
    "port-substitution",
    "query-substitution",
    "purpose-substitution",
    "metadata-digest-drift",
    "metadata-capability-drift",
    "metadata-endpoint-drift",
    "inbound-algorithm-none",
    "inbound-algorithm-hs256",
    "inbound-algorithm-ps256",
    "outbound-private-key-jwt",
    "outbound-client-secret-post",
    "outbound-assertion-algorithm",
    "private-idp-profile",
    "cache-close-before-teardown",
)
STAGES = ("preflight", "setup", "frozen", "workflow", "observed", "cleanup")
RUNTIME_ROOT = Path("/runtime")
RUNTIME_PYTHON = "/opt/aep-dev/.venv/bin/python"


class OIDCSetupError(RuntimeError):
    """Tooling, topology, dependency or fixture setup failed, never expected red."""


class OIDCCleanupError(RuntimeError):
    """Owned teardown or independent resource-absence proof failed."""


class OIDCOracleError(AssertionError):
    """A retained frozen product oracle failed; read the sanitized stage report."""


def diagnostic(exc):
    """Allowlisted class and project-relative frames only, no messages/locals."""
    frames = []
    trace = exc.__traceback__
    while trace is not None:
        filename = Path(trace.tb_frame.f_code.co_filename)
        try:
            relative = filename.resolve().relative_to(PROJECT.resolve())
        except ValueError:
            pass
        else:
            frames.append({"file": relative.as_posix(), "line": trace.tb_lineno})
        trace = trace.tb_next
    builtin = type(exc).__name__ if type(exc).__module__ == "builtins" else "Exception"
    return {"exception_class": builtin, "frames": frames[-8:]}


def validate_host_inputs():
    """Side-effect-free pytest external_target input gate; no Docker command."""
    image = os.environ.get("AEP_OIDC_RUNTIME_IMAGE", "")
    source = os.environ.get("AEP_OIDC_SOURCE_MANIFEST_SHA256", "")
    directory = Path(os.environ.get("AEP_OIDC_DIAGNOSTICS_DIR", ""))
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image) or not re.fullmatch(r"[0-9a-f]{64}", source):
        raise OIDCSetupError("driver-owned exact image and source manifest required")
    if not directory.is_absolute() or directory.is_symlink() or not directory.is_dir():
        raise OIDCSetupError("driver-owned private diagnostics directory required")
    info = directory.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise OIDCSetupError("unsafe diagnostics directory")
    return image, source, directory


def protected(path, value):
    foundation.protected_file(path, value)


def write_json(path, value):
    protected(path, json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def read_json(path):
    # Secrets may be read only as protected local files; never interpolate them
    # into CLI arguments, process environment, diagnostics or report records.
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        assert info.st_mode & 0o077 == 0 and info.st_size <= 2 * 1024 * 1024
        return json.load(stream)


def docker(*args, check=True, timeout=60):
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=timeout, check=False
    )
    if check and result.returncode:
        raise OIDCSetupError("oidc-runtime: owned Docker operation failed") from None
    return result


def await_file(path, seconds=30):
    deadline = time.monotonic() + seconds
    while not path.is_file():
        if time.monotonic() >= deadline:
            raise OIDCSetupError("oidc-runtime: prerequisite readiness failed")
        time.sleep(0.05)


def case_file(case, name):
    return RUNTIME_ROOT / "cases" / case / name


def case_id_from_host(host):
    host = host.rstrip(".").lower()
    suffix = ".issuer.example.invalid"
    if not host.endswith(suffix):
        return None
    requested = host[: -len(suffix)]
    # Return the declared constant, never the request-derived text, so file
    # paths below are built only from fixture-owned names.
    for declared in (*CASE_IDS, "preflight"):
        if requested == declared:
            return declared
    return None


def event(case, category, *, endpoint="none", role="issuer", value=1):
    """One atomic append of bounded, allowlisted observations; no request data."""
    assert case in {*CASE_IDS, "preflight"}
    assert category in {"dns-a", "dns-aaaa", "tcp", "sni", "http", "credential", "jwks-start"}
    assert endpoint in {"none", "discovery", "token", "jwks", "authorize", "undeclared"}
    assert role in {"issuer", "decoy"}
    row = json.dumps([category, endpoint, role, value], separators=(",", ":")) + "\n"
    descriptor = os.open(case_file(case, "events"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        assert os.write(descriptor, row.encode()) == len(row)
    finally:
        os.close(descriptor)


def events(case):
    path = case_file(case, "events")
    if not path.exists():
        return []
    assert path.stat().st_size <= 128 * 1024
    return [json.loads(row) for row in path.read_text().splitlines()]


def connection_totals():
    result = {}
    for role in ("issuer", "decoy"):
        path = RUNTIME_ROOT / (role + "-connections")
        content = path.read_bytes() if path.exists() else b""
        assert len(content) <= 16384 and content.replace(b"1\n", b"") == b""
        result[role] = len(content) // 2
    return result


def count(case, category, endpoint=None, role=None):
    return sum(
        row[3]
        for row in events(case)
        if row[0] == category
        and (endpoint is None or row[1] == endpoint)
        and (role is None or row[2] == role)
    )


def make_certificates(directory):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    now = datetime.now(UTC)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_subject_key_identifier = x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Owned OIDC fixture CA")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(ca_subject_key_identifier, critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )
    # The CA signing key is never persisted; leaf keys remain private ephemeral files.
    protected(directory / "ca.pem", ca.public_bytes(serialization.Encoding.PEM))
    for name, sans in {
        "issuer": [x509.DNSName("*.issuer.example.invalid")],
        "wrong": [x509.DNSName("wrong.example.invalid")],
        "api": [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))],
    }.items():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        leaf = (
            x509.CertificateBuilder()
            .subject_name(
                x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Owned fixture " + name)])
            )
            .issuer_name(ca_name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=2))
            .add_extension(x509.SubjectAlternativeName(sans), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(
                    ca_subject_key_identifier
                ),
                critical=False,
            )
            .sign(ca_key, hashes.SHA256())
        )
        protected(directory / (name + ".pem"), leaf.public_bytes(serialization.Encoding.PEM))
        protected(
            directory / (name + "-key.pem"),
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )


class OIDCRuntime:
    """Host-only exact resource owner. A context exit is part of test success."""

    def __init__(self):
        self.owner = "aep-oidc-" + uuid.uuid4().hex
        self.network = None
        self.containers = []
        self.temporary = None
        self.identity = {}
        self.diagnostics = None
        self.failed = False

    def __enter__(self):
        try:
            return self.start()
        except BaseException as exc:
            if self.diagnostics is not None:
                self.retain(
                    "host-setup", {"status": "failed", "category": "setup", **diagnostic(exc)}
                )
            self.close()
            if isinstance(exc, ModuleNotFoundError) and exc.name in {
                "ai_support.oidc_profile",
                "ai_support.oidc_jwks",
            }:
                raise
            raise OIDCSetupError(
                "oidc-runtime: setup failed; retained sanitized diagnostics"
            ) from None

    def start(self):
        self.image, self.source_digest, self.diagnostics = validate_host_inputs()
        for module in ("ai_support.oidc_profile", "ai_support.oidc_jwks"):
            importlib.import_module(module)
        metadata = json.loads(docker("image", "inspect", self.image).stdout)[0]
        assert metadata["Id"] == self.image and metadata["Os"] == "linux"
        labels = metadata["Config"].get("Labels") or {}
        assert labels.get("aep.oidc.source-manifest-sha256") == self.source_digest
        self.certifi_path = labels.get("aep.oidc.certifi-path", "")
        assert re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)+cacert\.pem", self.certifi_path)
        for name, path in (
            ("application", PROJECT / "uv.lock"),
            ("deployment", PROJECT / "deployment/uv.lock"),
        ):
            assert (
                labels.get("aep.oidc." + name + "-lock-sha256")
                == hashlib.sha256(path.read_bytes()).hexdigest()
            ), "runtime dependency image does not match frozen locks"
        docker("image", "inspect", POSTGRES_IMAGE)
        info = json.loads(docker("info", "--format", "{{json .}}").stdout)
        assert info["OSType"] == "linux"
        # Select an unused public-classified range only inside an isolated bridge.
        existing = docker("network", "ls", "--format", "{{.ID}}").stdout.splitlines()
        subnets = []
        for identifier in existing:
            value = json.loads(docker("network", "inspect", identifier).stdout)[0]
            config = value.get("IPAM", {}).get("Config")
            subnets.extend(
                ipaddress.ip_network(item["Subnet"], strict=False)
                for item in ([] if config is None else config)
                if item.get("Subnet")
            )
        for _ in range(64):
            network = ipaddress.ip_network(
                f"11.{secrets.randbelow(220) + 16}.{secrets.randbelow(254)}.0/24"
            )
            if not any(other.version == 4 and network.overlaps(other) for other in subnets):
                break
        else:
            raise RuntimeError("oidc-runtime: no conflict-free owned subnet")
        addresses = {
            role: str(network[offset])
            for role, offset in (("issuer", 10), ("decoy", 11), ("database", 20), ("runner", 30))
        }
        assert all(ipaddress.ip_address(value).is_global for value in addresses.values())
        self.temporary = Path(tempfile.mkdtemp(prefix=self.owner + "-"))
        self.directory = self.temporary
        self.directory_identity = (self.directory.stat().st_dev, self.directory.stat().st_ino)
        self.directory.chmod(0o700)
        (self.directory / "cases").mkdir(mode=0o700)
        (self.directory / "cases/preflight").mkdir(mode=0o700)
        write_json(
            self.directory / "cases/preflight/fixture.json",
            {
                "issuer": "https://preflight.issuer.example.invalid",
                "keys": [],
            },
        )
        make_certificates(self.directory)
        protected(self.directory / "postgres-password", secrets.token_urlsafe(32).encode())
        protected(
            self.directory / "resolv.conf",
            ("nameserver " + addresses["issuer"] + "\noptions timeout:1 attempts:1\n").encode(),
        )
        write_json(
            self.directory / "topology.json",
            {
                "owner": self.owner,
                "addresses": addresses,
                "subnet": str(network),
                "certifi_path": self.certifi_path,
                "runtime_image": self.image,
                "isolation": "trusted-daemon internal isolated bridge; no published ports or host services",
            },
        )
        result = docker(
            "network",
            "create",
            "--driver",
            "bridge",
            "--internal",
            "--ipv6=false",
            "--subnet",
            str(network),
            "--opt",
            "com.docker.network.bridge.gateway_mode_ipv4=isolated",
            "--opt",
            "com.docker.network.bridge.enable_ip_masquerade=false",
            "--label",
            LABEL + "=" + self.owner,
            self.owner,
        )
        self.network = result.stdout.strip()
        assert re.fullmatch(r"[0-9a-f]{64}", self.network)
        self.addresses = addresses
        self.launch(
            "database",
            POSTGRES_IMAGE,
            [
                "--env",
                "POSTGRES_USER=fixture_admin",
                "--env",
                "POSTGRES_PASSWORD_FILE=/tmp/oidc-postgres-password",
                "--mount",
                f"type=bind,src={self.directory},dst=/run/oidc-secret,readonly",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,size=16m",
                "--tmpfs",
                "/var/lib/postgresql:rw,nosuid,nodev,size=384m",
                "--entrypoint",
                "/bin/sh",
            ],
            [
                "-eu",
                "-c",
                "install -o postgres -g postgres -m 600 /run/oidc-secret/postgres-password /tmp/oidc-postgres-password\n"
                "exec /usr/local/bin/docker-entrypoint.sh postgres",
            ],
            memory="512m",
        )
        for role in ("issuer", "decoy"):
            self.launch(
                role,
                self.image,
                self.runtime_mounts(),
                [
                    RUNTIME_PYTHON,
                    "-B",
                    "/project/tests/fixtures/oidc_profile.py",
                    "authority",
                    role,
                ],
                memory="160m",
            )
            await_file(self.directory / (role + "-ready"))
        self.verify_topology()
        self.run_process("prepare", timeout=90)
        self.identity = {
            "owner": self.owner,
            "network_id": self.network,
            "runtime_image_id": self.image,
            "postgres_image": POSTGRES_IMAGE,
            "source_manifest_sha256": self.source_digest,
            "qualification": "real local DNS/TLS only; external IdP and OIDC-03 activation unqualified",
        }
        return self

    def runtime_mounts(self):
        return [
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--cap-drop=ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=64m",
            "--sysctl",
            "net.ipv4.ip_unprivileged_port_start=0",
            "--mount",
            f"type=bind,src={PROJECT},dst=/project,readonly",
            "--mount",
            f"type=bind,src={self.directory},dst=/runtime",
            "--mount",
            f"type=bind,src={self.directory / 'resolv.conf'},dst=/etc/resolv.conf,readonly",
            # httpx trust_env=False still uses certifi. Bind only this fixture CA
            # over the image's actual certifi bundle; never modify host trust.
            "--mount",
            f"type=bind,src={self.directory / 'ca.pem'},dst={self.certifi_path},readonly",
        ]

    def launch(self, role, image, options, command, *, memory):
        name = self.owner + "-" + role
        result = docker(
            "run",
            "--detach",
            "--pull=never",
            "--name",
            name,
            "--label",
            LABEL + "=" + self.owner,
            "--label",
            "aep.oidc.role=" + role,
            "--network",
            self.network,
            "--ip",
            self.addresses[role if role != "prepare" else "runner"],
            "--memory",
            memory,
            "--memory-swap",
            memory,
            "--cpus",
            "1",
            "--pids-limit",
            "128",
            "--log-driver",
            "none",
            *options,
            image,
            *command,
        )
        identifier = result.stdout.strip()
        assert re.fullmatch(r"[0-9a-f]{64}", identifier)
        self.containers.append(identifier)
        return identifier

    def verify_topology(self):
        network = json.loads(docker("network", "inspect", self.network).stdout)[0]
        assert network["Internal"] is True and network["EnableIPv6"] is False
        assert network["Options"]["com.docker.network.bridge.gateway_mode_ipv4"] == "isolated"
        assert network["Labels"][LABEL] == self.owner
        assert set(network["Containers"]) == set(self.containers)
        for identifier in self.containers:
            row = json.loads(docker("inspect", identifier).stdout)[0]
            assert row["Config"]["Labels"][LABEL] == self.owner
            assert row["HostConfig"]["Privileged"] is False
            assert not row["HostConfig"].get("PortBindings")
            assert not row["HostConfig"].get("PublishAllPorts")
            assert set(row["NetworkSettings"]["Networks"]) == {self.owner}
            assert not any(mount.get("Type") == "volume" for mount in row["Mounts"])
            assert not any(
                mount.get("Destination") == "/var/run/docker.sock" for mount in row["Mounts"]
            )

    def run_process(self, mode, case=None, timeout=60):
        assert mode in {"prepare", "case"}
        if mode == "case":
            assert case in CASE_IDS
        command = [RUNTIME_PYTHON, "-B", "/project/tests/fixtures/oidc_profile.py", mode]
        if case is not None:
            command.append(case)
        gate = "gate-" + (case or "prepare")
        command.append(gate)
        identifier = self.launch(
            "runner", self.image, self.runtime_mounts(), command, memory="512m"
        )
        report = None
        try:
            self.verify_topology()
            protected(self.directory / gate, b"topology-verified")
            result = docker("wait", identifier, timeout=timeout)
            report_path = self.directory / (
                "prepare-result.json" if case is None else "result-" + case + ".json"
            )
            if not report_path.is_file():
                self.retain(
                    case or "prepare",
                    {"status": "failed", "category": "missing-child-report", "case": case},
                )
                raise OIDCSetupError("owned runtime did not publish its required report")
            report = read_json(report_path)
            self.retain(case or "prepare", report)
            if result.stdout.strip() != "0" or report["status"] != "passed":
                category = report.get("category")
                if category == "cleanup":
                    raise OIDCCleanupError("owned API cleanup failed; retained report")
                if category in {"setup", "missing-child-report"}:
                    raise OIDCSetupError("runtime setup failed; retained report")
                raise OIDCOracleError("frozen product oracle failed; retained report")
            if case is not None:
                assert report["case"] == case and report["stages"] == list(STAGES[:-1])
                assert report["intervened"] is False
            return report
        except BaseException as exc:
            self.failed = True
            if report is None:
                self.retain(
                    case or "prepare",
                    {
                        "status": "failed",
                        "case": case,
                        "category": "runtime-control",
                        **diagnostic(exc),
                    },
                )
            raise
        finally:
            self.remove_container(identifier)

    def retain(self, name, report):
        assert name in {*CASE_IDS, "prepare", "host-setup", "host-cleanup", "issuer", "decoy"}
        assert self.diagnostics is not None
        record = {"owner": self.owner, "source_manifest_sha256": self.source_digest, **report}
        # Append-only report name preserves earlier failures across invocations.
        write_json(
            self.diagnostics / (self.owner + "-" + name + "-" + uuid.uuid4().hex + ".json"), record
        )

    def run_case(self, case):
        if self.failed:
            raise OIDCSetupError(
                "a prior failure ended this owned runtime; no further trial may start"
            )
        return self.run_process("case", case, timeout=100 if case == "approved-rotation" else 60)

    def remove_container(self, identifier):
        try:
            self._remove_container(identifier)
        except BaseException as exc:
            self.failed = True
            self.retain(
                "host-cleanup", {"status": "failed", "category": "cleanup", **diagnostic(exc)}
            )
            raise OIDCCleanupError(
                "exact owned container removal or absence verification failed"
            ) from None

    def _remove_container(self, identifier):
        row = json.loads(docker("inspect", identifier).stdout)[0]
        assert row["Config"]["Labels"][LABEL] == self.owner
        volumes = [item["Name"] for item in row["Mounts"] if item["Type"] == "volume"]
        if row["State"]["Running"]:
            docker("stop", "--time", "10", identifier)
        docker("rm", "--volumes", identifier)
        for volume in volumes:
            assert re.fullmatch(r"[a-zA-Z0-9_.-]+", volume)
            assert not docker(
                "volume", "ls", "--filter", "name=^" + volume + "$", "--format", "{{.Name}}"
            ).stdout.strip()
        assert not docker(
            "container",
            "ls",
            "--all",
            "--no-trunc",
            "--filter",
            "id=" + identifier,
            "--format",
            "{{.ID}}",
        ).stdout.strip()
        if identifier in self.containers:
            self.containers.remove(identifier)

    def close(self):
        try:
            self._close()
        except BaseException as exc:
            if self.diagnostics is not None:
                self.retain(
                    "host-cleanup", {"status": "failed", "category": "cleanup", **diagnostic(exc)}
                )
            raise OIDCCleanupError(
                "owned cleanup could not be verified; retained private runtime"
            ) from None

    def _close(self):
        if self.temporary is None and not self.containers and self.network is None:
            return
        # Reconcile ambiguous creation before retry/cleanup; exact owner labels
        # are unique to this invocation and no broad prune/remove is permitted.
        matches = docker(
            "container",
            "ls",
            "--all",
            "--no-trunc",
            "--filter",
            "label=" + LABEL + "=" + self.owner,
            "--format",
            "{{.ID}}",
        ).stdout.splitlines()
        for identifier in matches:
            self.remove_container(identifier)
        assert not docker(
            "container",
            "ls",
            "--all",
            "--filter",
            "label=" + LABEL + "=" + self.owner,
            "--format",
            "{{.ID}}",
        ).stdout.strip()
        networks = docker(
            "network",
            "ls",
            "--no-trunc",
            "--filter",
            "label=" + LABEL + "=" + self.owner,
            "--format",
            "{{.ID}}",
        ).stdout.splitlines()
        assert len(networks) <= 1
        for identifier in networks:
            row = json.loads(docker("network", "inspect", identifier).stdout)[0]
            assert row["Labels"][LABEL] == self.owner and not row["Containers"]
            docker("network", "rm", identifier)
        assert not docker(
            "network", "ls", "--filter", "label=" + LABEL + "=" + self.owner, "--format", "{{.ID}}"
        ).stdout.strip()
        self.network = None
        if self.temporary is not None:
            for role in ("issuer", "decoy"):
                path = self.directory / (role + "-failure.json")
                if path.is_file():
                    self.retain(role, read_json(path))
            info = self.directory.lstat()
            assert stat.S_ISDIR(info.st_mode) and not self.directory.is_symlink()
            assert self.directory.parent.resolve() == Path(tempfile.gettempdir()).resolve()
            assert self.directory.name.startswith(self.owner + "-")
            assert (info.st_dev, info.st_ino) == self.directory_identity
            shutil.rmtree(self.directory)
            assert not self.directory.exists()
            self.temporary = None
            self.retain(
                "host-cleanup",
                {"status": "passed", "category": "cleanup", "owned_resources_absent": True},
            )

    def __exit__(self, *_):
        self.close()


def topology_preflight():
    import certifi

    topology = read_json(RUNTIME_ROOT / "topology.json")
    assert Path(certifi.where()) == Path(topology["certifi_path"])
    assert Path(certifi.where()).read_bytes() == (RUNTIME_ROOT / "ca.pem").read_bytes()
    assert socket.gethostname() and sys.platform == "linux"
    # No active probe to the Internet/host is needed or permitted: Linux route
    # inventory proves there is no route outside this exact owned link.
    routes = Path("/proc/net/route").read_text().splitlines()[1:]
    allowed = ipaddress.ip_network(topology["subnet"])
    observed = []
    for line in routes:
        fields = line.split()
        destination = ipaddress.IPv4Address(struct.pack("<I", int(fields[1], 16)))
        gateway = ipaddress.IPv4Address(struct.pack("<I", int(fields[2], 16)))
        mask = ipaddress.IPv4Address(struct.pack("<I", int(fields[7], 16)))
        network = ipaddress.IPv4Network((str(destination), str(mask)), strict=False)
        assert gateway == ipaddress.IPv4Address("0.0.0.0")
        assert network == allowed, "undeclared/default route in runtime container"
        observed.append(network)
    assert observed == [allowed]
    # IPv6 must not provide a second route; only loopback/unreachable defaults.
    for line in Path("/proc/net/ipv6_route").read_text().splitlines():
        fields = line.split()
        assert fields[-1] == "lo" and int(fields[4], 16) == 0
    expected = "nameserver " + topology["addresses"]["issuer"]
    assert Path("/etc/resolv.conf").read_text().splitlines()[0] == expected
    return topology


class Database:
    """Reuse foundation SQL access, provisioner and migrations in an owned link."""

    connect = foundation.DatabaseFixture.connect
    observe = foundation.DatabaseFixture.observe

    def __init__(self, data):
        self.runtime_urls = data["runtime"]
        self.migration_urls = data["migrations"]
        self.observer_urls = data["observer"]
        self.bindings = data["bindings"]


def prepare_database():
    import psycopg
    from aep_deployment.domain_storage import provision_domain_databases
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from ai_support.db.migrate import migrate

    topology = topology_preflight()
    # Independent fixture readiness: a separate preflight hostname and no
    # product/auth/session calls. This cannot warm a product resolver or cache.
    import httpx

    hostname = "preflight.issuer.example.invalid"
    addresses = {row[4][0] for row in socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)}
    assert addresses == {topology["addresses"]["issuer"]}
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=3) as client:
        response = client.get("https://" + hostname + "/.well-known/openid-configuration")
        assert response.status_code == 200
        assert response.json() == metadata_for("https://" + hostname)
    connection = {
        "host": topology["addresses"]["database"],
        "port": 5432,
        "user": "fixture_admin",
        "dbname": "fixture_admin",
        "connect_timeout": 2,
        "password": (RUNTIME_ROOT / "postgres-password").read_text(),
    }
    deadline = time.monotonic() + 45
    while True:
        try:
            admin = psycopg.connect(**connection, autocommit=True)
            break
        except psycopg.OperationalError:
            if time.monotonic() >= deadline:
                raise RuntimeError("oidc-runtime: database readiness failed") from None
            time.sleep(0.1)
    bindings, credentials, runtime, migrations, observer = {}, {}, {}, {}, {}
    observer_password = secrets.token_urlsafe(32)
    with admin:
        assert admin.execute("SHOW server_version").fetchone()[0].startswith("18.6")
        admin.execute(
            sql.SQL(
                "CREATE ROLE aep_fixture_observer LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS PASSWORD {}"
            ).format(sql.Literal(observer_password))
        )
        admin.execute("GRANT pg_read_all_data TO aep_fixture_observer")
        for domain, prefix in foundation.DOMAINS.items():
            name = domain.removesuffix("_db")
            binding = {
                "database_name": domain,
                "cluster_binding_id": "owned-oidc-cluster",
                "owner_role": prefix + "_owner",
                "runtime_role": prefix + "_runtime",
                "migration_role": prefix + "_migration",
                "pool_limit": 2,
                "migration_ledger": "aep." + name + "_migrations",
                "object_namespace": name + "-artifacts",
                "runtime_secret_ref": name + "-runtime",
                "migration_secret_ref": name + "-migration",
                "runtime_database_access": [domain],
                "migration_database_access": [domain],
            }
            bindings[name] = binding
            for kind, target in (("runtime", runtime), ("migration", migrations)):
                password = secrets.token_urlsafe(32)
                path = RUNTIME_ROOT / binding[kind + "_secret_ref"]
                protected(path, password.encode())
                credentials[binding[kind + "_secret_ref"]] = path
                target[domain] = make_conninfo(
                    **{
                        **connection,
                        "dbname": domain,
                        "user": binding[kind + "_role"],
                        "password": password,
                    }
                )
            observer[domain] = make_conninfo(
                **{
                    **connection,
                    "dbname": domain,
                    "user": "aep_fixture_observer",
                    "password": observer_password,
                }
            )
        provision_domain_databases(make_conninfo(**connection), bindings, credentials)
        for domain in foundation.DOMAINS:
            admin.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO aep_fixture_observer").format(
                    sql.Identifier(domain)
                )
            )
    migrate(migrations, bindings)
    write_json(
        RUNTIME_ROOT / "database.json",
        {
            "runtime": runtime,
            "migrations": migrations,
            "observer": observer,
            "bindings": bindings,
        },
    )
    write_json(RUNTIME_ROOT / "prepare-result.json", {"status": "passed"})


def metadata_for(issuer):
    return {
        "issuer": issuer,
        "authorization_endpoint": issuer + "/authorize",
        "token_endpoint": issuer + "/token",
        "jwks_uri": issuer + "/jwks",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic"],
        "code_challenge_methods_supported": ["S256"],
        "authorization_response_iss_parameter_supported": True,
        "claims_supported": ["iss", "sub", "aud", "exp", "iat", "nonce", "auth_time"],
    }


def profile_for(issuer):
    from ai_support.contracts import canonical_json

    return {
        "profile_id": "runtime-approved-profile",
        "issuer": issuer,
        "authorization_endpoint": issuer + "/authorize",
        "token_endpoint": issuer + "/token",
        "jwks_uri": issuer + "/jwks",
        "client_auth_method": "client_secret_basic",
        "id_token_algorithms": ["RS256"],
        "authorization_response_iss_supported": True,
        "pkce_s256": True,
        "auth_time_max_age": True,
        "client_assertion_algorithm": None,
        "metadata_digest": hashlib.sha256(canonical_json(metadata_for(issuer))).hexdigest(),
    }


def jwk(key, kid):
    numbers = key.public_key().public_numbers()
    return {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": foundation.b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        "e": foundation.b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
    }


class DNSHandler(socketserver.BaseRequestHandler):
    """Minimal authoritative A/AAAA UDP DNS, no cache and never a forwarder."""

    def handle(self):
        data, channel = self.request
        if len(data) < 12 or struct.unpack("!H", data[4:6])[0] != 1:
            return
        cursor, labels = 12, []
        while cursor < len(data) and data[cursor]:
            length = data[cursor]
            if length > 63 or cursor + 1 + length > len(data):
                return
            labels.append(data[cursor + 1 : cursor + 1 + length].decode("ascii"))
            cursor += length + 1
        cursor += 1
        if cursor + 4 > len(data):
            return
        host = ".".join(labels)
        qtype, qclass = struct.unpack("!HH", data[cursor : cursor + 4])
        question = data[12 : cursor + 4]
        case = case_id_from_host(host)
        answer = b""
        if case is not None and case_file(case, "fixture.json").exists() and qclass == 1:
            if qtype in (1, 28):
                event(case, "dns-a" if qtype == 1 else "dns-aaaa")
            if qtype == 1:
                topology = read_json(RUNTIME_ROOT / "topology.json")
                address = topology["addresses"]["issuer"]
                if case == "private-address":
                    address = "10.23.45.67"
                elif case == "link-local-address":
                    address = "169.254.169.254"
                elif case == "reserved-address":
                    address = "192.0.2.1"
                elif case == "dns-rebinding" and count(case, "dns-a") > 1:
                    address = "127.0.0.1"
                elif case == "public-pinning" and count(case, "dns-a") > 1:
                    address = topology["addresses"]["decoy"]
                elif case == "fresh-private-dns" and count(case, "http", "discovery"):
                    address = "10.23.45.67"
                answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 0, 4) + socket.inet_aton(address)
            rcode = 0
        else:
            rcode = 3
        header = data[:2] + struct.pack("!HHHHH", 0x8400 | rcode, 1, bool(answer), 0, 0)
        channel.sendto(header + question + answer, self.client_address)


class AuthorityServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def get_request(self):
        sock, address = self.socket.accept()
        descriptor = os.open(
            RUNTIME_ROOT / (self.role + "-connections"),
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o600,
        )
        try:
            assert os.write(descriptor, b"1\n") == 2
        finally:
            os.close(descriptor)
        # Independent TCP totals increment before TLS. Per-case attribution on
        # SNI is additional evidence, never a replacement for this accept count.
        sock.settimeout(5)
        try:
            return self.context.wrap_socket(sock, server_side=True), address
        except BaseException:
            sock.close()
            raise

    def handle_error(self, *_):
        # A rejected certificate or cancelled connection must not leak headers.
        return


class AuthorityHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        return

    def do_GET(self):
        self.respond()

    def do_POST(self):
        self.respond()

    def respond(self):
        host = self.headers.get("Host", "").split(":", 1)[0]
        case = case_id_from_host(host)
        if case is None:
            self.send_error(400)
            return
        fixture = read_json(case_file(case, "fixture.json"))
        endpoint = {
            "/.well-known/openid-configuration": "discovery",
            "/token": "token",
            "/jwks": "jwks",
            "/authorize": "authorize",
        }.get(self.path, "undeclared")
        role = self.server.role
        event(case, "http", endpoint=endpoint, role=role)
        if role == "decoy" or endpoint in {"undeclared", "authorize"}:
            self.send_body(400, b"{}")
            return
        if case == "redirect-" + endpoint:
            self.send_response(302)
            self.send_header("Location", fixture["issuer"] + "/undeclared")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if endpoint == "discovery":
            document = metadata_for(fixture["issuer"])
            if case == "metadata-digest-drift":
                document["fixture_extra_metadata"] = True
            elif case == "metadata-capability-drift":
                document["token_endpoint_auth_methods_supported"] = ["private_key_jwt"]
            elif case == "metadata-endpoint-drift":
                document["jwks_uri"] = fixture["issuer"] + "/other-jwks"
            elif case in {"path-substitution", "port-substitution", "query-substitution"}:
                document["token_endpoint"] = fixture["substituted_endpoint"]
            elif case == "purpose-substitution":
                document["token_endpoint"] = fixture["issuer"] + "/jwks"
            body = json.dumps(document, separators=(",", ":")).encode()
            if case.startswith("response-"):
                limit = 256 * 1024 + (case == "response-over-256k")
                body += b" " * (limit - len(body))
            self.send_body(200, body, trickle=case == "whole-deadline")
        elif endpoint == "jwks":
            event(case, "jwks-start", endpoint="jwks", role=role)
            first_path = case_file(case, "first-jwks-at")
            with suppress(FileExistsError):
                protected(first_path, str(time.monotonic()).encode())
            keys = [fixture["keys"][0]]
            if (
                case == "approved-rotation"
                and time.monotonic() >= float(first_path.read_text()) + 2
            ):
                keys = [fixture["keys"][1]]
            if case in {"jwks-32", "jwks-33"}:
                keys = [
                    {**keys[0], "kid": "key-" + str(index)}
                    for index in range(32 + (case == "jwks-33"))
                ]
                keys[0]["kid"] = "initial-key"
            self.send_body(
                200,
                json.dumps({"keys": keys}).encode(),
                trickle=case == "cache-close-before-teardown",
            )
        elif endpoint == "token":
            self.token(case, fixture, role)

    def token(self, case, fixture, role):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= 32768:
            self.send_body(400, b"{}")
            return
        form = parse_qs(self.rfile.read(length).decode(), strict_parsing=True)
        code = form.get("code", [""])[0]
        if re.fullmatch(r"[0-9a-f]{32}", code) is None:
            self.send_body(400, b"{}")
            return
        # Select the issuance among files the fixture itself wrote; the
        # request value is only compared, never used to build a path.
        path = next(
            (
                entry
                for entry in case_file(case, "fixture.json").parent.iterdir()
                if entry.name == code + ".json"
            ),
            None,
        )
        if path is None:
            raise FileNotFoundError("issuance")
        issuance = read_json(path)
        authorization = (
            "Basic "
            + base64.b64encode(
                ("runtime-client:" + case_file(case, "client-secret").read_text()).encode()
            ).decode()
        )
        valid = (
            self.command == "POST"
            and form.get("grant_type") == ["authorization_code"]
            and form.get("redirect_uri") == [issuance["redirect_uri"]]
            and foundation.b64url(
                hashlib.sha256(form.get("code_verifier", [""])[0].encode()).digest()
            )
            == issuance["challenge"]
            and secrets.compare_digest(self.headers.get("Authorization", ""), authorization)
        )
        event(case, "credential", endpoint="token", role=role, value=int(valid))
        if not valid:
            self.send_body(400, b"{}")
            return
        path.unlink()
        self.send_body(
            200,
            json.dumps(
                {
                    "id_token": issuance["id_token"],
                    "token_type": "Bearer",
                    "expires_in": 600,
                    "access_token": secrets.token_urlsafe(32),
                }
            ).encode(),
        )

    def send_body(self, status, body, *, trickle=False):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            if trickle:
                # Small fragments keep each socket read below three seconds
                # while exceeding the real whole-operation three-second cap.
                for byte in body[:12]:
                    self.wfile.write(bytes([byte]))
                    self.wfile.flush()
                    time.sleep(0.4)
                self.wfile.write(body[12:])
            else:
                self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            pass


def serve_authority(role):
    topology_preflight()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(RUNTIME_ROOT / "issuer.pem", RUNTIME_ROOT / "issuer-key.pem")
    wrong = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    wrong.load_cert_chain(RUNTIME_ROOT / "wrong.pem", RUNTIME_ROOT / "wrong-key.pem")

    def sni(sock, host, _context):
        case = case_id_from_host(host or "")
        if case is None:
            raise ssl.SSLError("undeclared fixture TLS name")
        event(case, "tcp", role=role)
        event(case, "sni", role=role)
        if case == "wrong-tls-identity":
            sock.context = wrong

    context.sni_callback = sni
    server = AuthorityServer(("0.0.0.0", 443), AuthorityHandler)
    server.context, server.role = context, role
    if role == "issuer":
        dns = socketserver.ThreadingUDPServer(("0.0.0.0", 53), DNSHandler)
        dns.daemon_threads = True
        threading.Thread(target=dns.serve_forever, daemon=True).start()
    protected(RUNTIME_ROOT / (role + "-ready"), b"ready")
    server.serve_forever()


class World:
    """One frozen case; only normal browser/IdP and shutdown actions follow setup."""

    def __init__(self, case):
        self.cancel_event = threading.Event()
        self.case = case
        self.database = Database(read_json(RUNTIME_ROOT / "database.json"))
        self.directory = RUNTIME_ROOT / "cases" / case
        self.directory.mkdir(mode=0o700)
        self.tenant = "tenant-" + uuid.uuid4().hex
        self.slug = "oidc-" + uuid.uuid4().hex
        self.provider = "issuer-" + uuid.uuid4().hex
        self.person = "person-" + uuid.uuid4().hex
        self.subject = "subject-" + uuid.uuid4().hex
        self.issuer = "https://" + case + ".issuer.example.invalid"
        self.server = self.thread = self.client = self.listener = None
        self.custody = None
        self.restorations = []
        self.lifecycle = []
        self.active_fetches = set()
        self.product_issuer = None
        self.frozen = False
        self.stages = ["preflight"]

    def __enter__(self):
        try:
            return self.start()
        except BaseException:
            self.close()
            raise

    def observe_lifecycle(self):
        from ai_support.db.pool import DomainPool
        from ai_support.oidc_jwks import JWKSCache
        from ai_support.security import IssuerHTTP

        get = JWKSCache.get
        cache_close = JWKSCache.close
        issuer_init = IssuerHTTP.__init__
        issuer_close = IssuerHTTP.close
        pool_close = DomainPool.close
        active, trace = self.active_fetches, self.lifecycle

        async def observed_get(cache, *, profile_digest, endpoint, kid, fetch):
            async def observed_fetch():
                task = asyncio.current_task()
                active.add(task)
                try:
                    return await fetch()
                finally:
                    active.discard(task)

            return await get(
                cache,
                profile_digest=profile_digest,
                endpoint=endpoint,
                kid=kid,
                fetch=observed_fetch,
            )

        async def observed_cache_close(cache):
            trace.append(("cache-enter", len(active)))
            result = await cache_close(cache)
            trace.append(("cache-exit", len(active)))
            return result

        def observed_issuer_init(issuer, *args, **kwargs):
            issuer_init(issuer, *args, **kwargs)
            if self.product_issuer is None:
                self.product_issuer = issuer

        def observed_issuer_close(issuer):
            if issuer is self.product_issuer:
                trace.append(("issuer", len(active)))
            return issuer_close(issuer)

        def observed_pool_close(pool, *args, **kwargs):
            trace.append(("pool", len(active)))
            return pool_close(pool, *args, **kwargs)

        # Observation is declared before freeze. Wrappers never inject a result,
        # cancel/finish work, change time, or supply a different network path.
        for cls, name, replacement in (
            (JWKSCache, "get", observed_get),
            (JWKSCache, "close", observed_cache_close),
            (IssuerHTTP, "__init__", observed_issuer_init),
            (IssuerHTTP, "close", observed_issuer_close),
            (DomainPool, "close", observed_pool_close),
        ):
            self.restorations.append((cls, name, getattr(cls, name)))
            setattr(cls, name, replacement)

    def start(self):
        import httpx
        import uvicorn
        from aep_deployment.foundation import seed_identity_fixture
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        from ai_support.api import create_app
        from ai_support.contracts import canonical_json

        self.stages.append("setup")
        self.keys = [
            rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)
        ]
        # Persist only private fixture key files, never observations/results.
        for index, key in enumerate(self.keys):
            protected(
                self.directory / ("signing-" + str(index) + ".pem"),
                key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                ),
            )
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(64)
        self.origin = "https://127.0.0.1:" + str(self.listener.getsockname()[1])
        self.profile = profile_for(self.issuer)
        fixture = {
            "issuer": self.issuer,
            "case": self.case,
            "keys": [jwk(self.keys[0], "initial-key"), jwk(self.keys[1], "rotated-key")],
            "rotation_policy": "replace with key 2 two seconds after first observed JWKS fetch",
        }
        substituted = {
            "path-substitution": self.issuer + "/other-token",
            "port-substitution": self.issuer + ":444/token",
            "query-substitution": self.issuer + "/token?target=other",
        }.get(self.case)
        document = metadata_for(self.issuer)
        if substituted:
            fixture["substituted_endpoint"] = substituted
            document["token_endpoint"] = substituted
        elif self.case == "purpose-substitution":
            document["token_endpoint"] = self.issuer + "/jwks"
        elif self.case == "metadata-capability-drift":
            document["token_endpoint_auth_methods_supported"] = ["private_key_jwt"]
        elif self.case == "metadata-endpoint-drift":
            document["jwks_uri"] = self.issuer + "/other-jwks"
        # Pin the changed document digest for capability/relationship tests so a
        # mere digest mismatch cannot impersonate those independent denials.
        if self.case in {
            "path-substitution",
            "port-substitution",
            "query-substitution",
            "purpose-substitution",
            "metadata-capability-drift",
            "metadata-endpoint-drift",
        }:
            self.profile["metadata_digest"] = hashlib.sha256(canonical_json(document)).hexdigest()
        if self.case == "outbound-private-key-jwt":
            self.profile.update(
                client_auth_method="private_key_jwt", client_assertion_algorithm="RS256"
            )
        elif self.case == "outbound-client-secret-post":
            self.profile["client_auth_method"] = "client_secret_post"
        elif self.case == "outbound-assertion-algorithm":
            # Schema-valid independent outbound choice, while inbound stays
            # RS256. Refusal proves disabled profile support, not outbound crypto.
            self.profile.update(
                client_auth_method="private_key_jwt", client_assertion_algorithm="PS256"
            )
        elif self.case == "private-idp-profile":
            self.issuer = "https://10.23.45.67"
            self.profile = profile_for(self.issuer)
            fixture["issuer"] = self.issuer
        write_json(self.directory / "fixture.json", fixture)
        protected(self.directory / "client-secret", secrets.token_urlsafe(32).encode())
        self.custody = foundation.FixtureSecretCustody(
            self.directory / "custody",
            ca_file=RUNTIME_ROOT / "ca.pem",
            cert_file=RUNTIME_ROOT / "api.pem",
            key_file=RUNTIME_ROOT / "api-key.pem",
        )
        credential_location = self.custody.add_secret(
            "client", (self.directory / "client-secret").read_text()
        )
        self.custody.start()
        session_secret = secrets.token_bytes(32)
        now = datetime.now(UTC)
        connection = {
            "tenant_id": self.tenant,
            "identity_provider_id": self.provider,
            "display_name": "Owned OIDC profile fixture",
            "entra_directory_id": None,
            "client_id": "runtime-client",
            "issuer": self.issuer,
            "redirect_uri": self.origin + "/auth/callback/" + self.provider,
            "scopes": ["openid", "profile", "email"],
            "revision": 1,
            "draft_digest": hashlib.sha256(b"owned-runtime-precondition").hexdigest(),
            "active_revision": 1,
            "state": "active",
            "credential": {
                "credential_generation": 1,
                "status": "verified",
                "expires_at": (now + timedelta(hours=2)).isoformat(),
                "method": "client_secret",
                "expires_at_source": "administrator",
                "certificate_sha256": None,
            },
            "test_receipt_id": "setup-only-not-oidc03-qualification",
            "provider_kind": "oidc",
            "provider_profile_id": self.profile["profile_id"],
            "metadata_digest": self.profile["metadata_digest"],
            "first_activated_at": now.isoformat(),
        }
        records = {
            "schema_version": 1,
            "tenants": [
                {
                    "tenant_id": self.tenant,
                    "slug": self.slug,
                    "display_name": "Owned trial",
                    "authorization_revision": 1,
                }
            ],
            "identity_providers": [
                {
                    "connection": connection,
                    "profile": self.profile,
                    "credential_location": credential_location,
                }
            ],
            "principals": [
                {
                    "tenant_id": self.tenant,
                    "principal_id": self.person,
                    "identity_provider_id": self.provider,
                    "issuer": self.issuer,
                    "subject": self.subject,
                    "email": "person@example.invalid",
                    "display_name": "Owned person",
                    "access_state": "active",
                    "authorization_revision": 1,
                }
            ],
            "groups": [],
            "group_memberships": [],
            "role_assignments": [],
        }
        # This existing setup adapter inserts identity preconditions, never
        # transactions/sessions and never acceptance receipts for this slice.
        seed_identity_fixture(
            self.database.migration_urls,
            records,
            bindings=self.database.bindings,
        )
        assert self.sessions() == [] and self.transactions() == 0
        self.observe_lifecycle()
        app = create_app(
            {
                "deployment_id": "owned-oidc-runtime",
                "public_origin": self.origin,
                "contracts_dir": str(PROJECT / "docs/contracts"),
                "database_urls": {"application_db": self.database.runtime_urls["application_db"]},
                "database_binding": self.database.bindings["application"],
                "session_secret": session_secret,
                **self.custody.runtime_settings(),
            },
            oidc_http=None,
            resolve_host=None,
            cancel_event=self.cancel_event,
        )
        self.server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                access_log=False,
                log_config=None,
                log_level="critical",
                ssl_certfile=str(RUNTIME_ROOT / "api.pem"),
                ssl_keyfile=str(RUNTIME_ROOT / "api-key.pem"),
                limit_concurrency=64,
                timeout_graceful_shutdown=0.1 if self.case == "cache-close-before-teardown" else 5,
                proxy_headers=False,
                workers=1,
            )
        )
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.listener]}, daemon=True
        )
        self.thread.start()
        self.tls = ssl.create_default_context(cafile=str(RUNTIME_ROOT / "ca.pem"))
        self.client = self.new_browser()
        deadline = time.monotonic() + 15
        while True:
            assert self.thread.is_alive(), "owned API exited before readiness"
            try:
                response = self.client.get("/v1/session")
                assert response.status_code == 401
                break
            except httpx.TransportError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("oidc-runtime: API readiness failed") from None
                time.sleep(0.05)
        self.connections_before = connection_totals()
        self.stages.append("frozen")
        self.frozen = True
        return self

    def new_browser(self):
        import httpx

        return httpx.Client(
            base_url=self.origin,
            verify=self.tls,
            follow_redirects=False,
            trust_env=False,
            timeout=6,
        )

    def sessions(self):
        return self.database.observe(
            "SELECT principal_id,identity_provider_id,provider_revision FROM aep.sessions WHERE tenant_id=%s ORDER BY session_hash",
            (self.tenant,),
        )

    def transactions(self):
        return self.database.observe(
            "SELECT count(*) FROM aep.oidc_transactions WHERE tenant_id=%s", (self.tenant,)
        )[0][0]

    def start_login(self, browser=None):
        assert self.frozen
        return (browser or self.client).get(
            "/auth/login", params={"tenant": self.slug, "connection_id": self.provider}
        )

    def issuance(self, redirect, *, kid="initial-key", algorithm="RS256"):
        import jwt

        assert redirect.status_code == 303
        location = urlsplit(redirect.headers["Location"])
        assert location.scheme == "https" and location.netloc == urlsplit(self.issuer).netloc
        assert location.path == "/authorize" and location.fragment == ""
        query = parse_qs(location.query, strict_parsing=True)
        assert query["response_type"] == ["code"] and query["client_id"] == ["runtime-client"]
        assert query["code_challenge_method"] == ["S256"] and query["max_age"] == ["3600"]
        assert set(query["scope"][0].split()) == {"openid", "profile", "email"}
        assert query["redirect_uri"] == [self.origin + "/auth/callback/" + self.provider]
        assert len(query["state"][0]) >= 32 and len(query["nonce"][0]) >= 32
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "aud": "runtime-client",
            "sub": self.subject,
            "nonce": query["nonce"][0],
            "iat": now,
            "exp": now + 600,
            "auth_time": now,
            "email": "person@example.invalid",
            "name": "Owned person",
        }
        key = self.keys[1 if kid == "rotated-key" else 0]
        if algorithm == "none":
            key = ""
        elif algorithm == "HS256":
            key = secrets.token_bytes(32)
        token = jwt.encode(claims, key, algorithm=algorithm, headers={"kid": kid})
        code = uuid.uuid4().hex
        write_json(
            self.directory / (code + ".json"),
            {
                "id_token": token,
                "challenge": query["code_challenge"][0],
                "redirect_uri": query["redirect_uri"][0],
            },
        )
        return {"state": query["state"][0], "code": code, "iss": self.issuer}

    def callback(self, callback, browser=None):
        return (browser or self.client).get("/auth/callback/" + self.provider, params=callback)

    def login(self, *, browser=None, kid="initial-key", algorithm="RS256"):
        redirect = self.start_login(browser)
        if redirect.status_code != 303:
            return redirect
        return self.callback(self.issuance(redirect, kid=kid, algorithm=algorithm), browser)

    def assert_denied(self, response, *, sessions=0, token_requests=None, jwks_requests=None):
        assert response.status_code in {400, 401, 403, 503}, (
            "unexpected boundary failure is not denial proof"
        )
        assert len(self.sessions()) == sessions
        if token_requests is not None:
            assert count(self.case, "http", "token") == token_requests
        if jwks_requests is not None:
            assert count(self.case, "http", "jwks") == jwks_requests
        assert count(self.case, "http", "undeclared") == 0

    def assert_accepted(self, response, *, sessions=1):
        assert response.status_code == 303 and response.headers["Location"] == "/"
        assert len(self.sessions()) == sessions
        assert all(row == (self.person, self.provider, 1) for row in self.sessions())
        current = self.client.get("/v1/session")
        assert current.status_code == 200
        assert count(self.case, "credential", "token") >= 1
        assert count(self.case, "http", "undeclared") == 0

    def close(self):
        self.cancel_event.set()
        try:
            self._close()
        except BaseException:
            raise OIDCCleanupError("product lifespan did not reconcile its owned work") from None

    def _close(self):
        if self.client is not None:
            self.client.close()
            self.client = None
        if self.server is not None:
            self.server.should_exit = True
        if self.thread is not None:
            self.thread.join(timeout=12)
            assert not self.thread.is_alive(), "owned API shutdown did not reconcile work"
        if self.listener is not None:
            self.listener.close()
        # Close fixture custody only after the exact product app has stopped.
        if self.custody is not None:
            self.custody.close()
            self.custody = None
        # Restore observations only after the exact app has fully stopped.
        for cls, name, original in reversed(self.restorations):
            setattr(cls, name, original)
        self.restorations.clear()
        if self.frozen:
            labels = [row[0] for row in self.lifecycle]
            assert labels == ["cache-enter", "cache-exit", "issuer", "pool"]
            assert all(row[1] == 0 for row in self.lifecycle[1:])
            assert not self.active_fetches
        self.server = self.thread = self.listener = None

    def __exit__(self, *_):
        self.close()


def transport_substitution_oracle(world):
    """Independent real boundary: attempted transport controls cause no DNS/TLS."""
    from ai_support.oidc_profile import OIDCProfile
    from ai_support.security import IssuerHTTP

    profile = OIDCProfile.from_mapping(profile_for(world.issuer))
    candidate = {
        "path-substitution": world.issuer + "/other-token",
        "port-substitution": world.issuer + ":444/token",
        "query-substitution": world.issuer + "/token?target=other",
        "purpose-substitution": world.issuer + "/jwks",
    }[world.case]
    before = events(world.case)
    connections_before = connection_totals()
    try:
        profile.require_endpoint("token", candidate)
    except ValueError:
        pass
    else:
        raise AssertionError("exact approved endpoint was not enforced")

    async def trial():
        issuer = IssuerHTTP(None, None)
        try:
            attempts = [
                ("POST", "token", {"url": candidate}),
                ("POST", "token", {"headers": {"Host": "other.example.invalid"}}),
                ("POST", "token", {"extensions": {"sni_hostname": "other.example.invalid"}}),
                ("POST", "token", {"follow_redirects": True}),
                ("POST", "token", {"timeout": 30}),
                ("POST", "token", {"verify": False}),
                ("GET", "authorization", {}),
                ("POST", "jwks", {}),
                ("GET", "token", {}),
            ]
            for method, purpose, options in attempts:
                try:
                    await issuer.request(method, profile=profile, purpose=purpose, **options)
                except ValueError:
                    pass
                else:
                    raise AssertionError("transport control substitution was not refused")
                assert events(world.case) == before
                assert connection_totals() == connections_before
        finally:
            assert issuer.close() == 0

    asyncio.run(trial())


def run_oracle(world):
    from concurrent.futures import ThreadPoolExecutor

    case = world.case
    world.stages.append("workflow")
    if case in {"public-pinning", "dns-rebinding"}:
        response = world.start_login()
        assert response.status_code == 303
        assert count(case, "dns-a") == 1
        assert count(case, "http", "discovery", "issuer") == 1
        assert count(case, "sni", role="issuer") == 1
        assert count(case, "http", role="decoy") == 0
        assert connection_totals() == {
            "issuer": world.connections_before["issuer"] + 1,
            "decoy": world.connections_before["decoy"],
        }
        assert not world.sessions() and world.transactions() == 1
    elif case in {
        "path-substitution",
        "port-substitution",
        "query-substitution",
        "purpose-substitution",
    }:
        # Both direct misuse and discovery drift are exercised. The fixture never
        # forwards a substituted token endpoint or pre-satisfies its denial.
        transport_substitution_oracle(world)
        world.assert_denied(world.login(), token_requests=0, jwks_requests=0)
        assert world.transactions() == 0
    elif case == "unknown-key-burst":

        def attempt(index):
            with world.new_browser() as browser:
                return world.login(browser=browser, kid="unknown-" + str(index)).status_code

        with ThreadPoolExecutor(max_workers=4) as workers:
            responses = list(workers.map(attempt, range(16)))
        assert all(status in {400, 401, 403, 503} for status in responses)
        assert count(case, "http", "token") == 16
        assert count(case, "credential", "token") == 16
        assert count(case, "http", "jwks") == 1
        assert not world.sessions() and world.transactions() == 0
    elif case == "approved-rotation":
        world.assert_accepted(world.login())
        first = float(case_file(case, "first-jwks-at").read_text())
        # The authority's declared autonomous schedule changes only keys, never
        # metadata/endpoints/profile. No fixture mutation is made after freeze.
        while time.monotonic() < first + 2.2:
            time.sleep(0.05)
        world.assert_denied(
            world.login(kid="rotated-key"), sessions=1, token_requests=2, jwks_requests=1
        )
        while time.monotonic() < first + 30.2:
            time.sleep(0.05)
        world.assert_accepted(world.login(kid="rotated-key"), sessions=2)
        assert count(case, "http", "jwks") == 2
        assert time.monotonic() - first >= 30
    elif case == "cache-close-before-teardown":
        import httpx

        redirect = world.start_login()
        callback = world.issuance(redirect)

        def request():
            try:
                world.client.get("/auth/callback/" + world.provider, params=callback, timeout=0.25)
            except httpx.TimeoutException:
                return "caller-cancelled"
            return "unexpected-completion"

        with ThreadPoolExecutor(max_workers=1) as worker:
            pending = worker.submit(request)
            deadline = time.monotonic() + 2
            while not count(case, "jwks-start"):
                assert time.monotonic() < deadline
                time.sleep(0.01)
            assert pending.result(timeout=1) == "caller-cancelled"
            # Declared deployment shutdown cancels the active ASGI request after
            # 100ms. It never cancels/completes the cache fetch directly.
            world.server.should_exit = True
            world.thread.join(timeout=8)
            assert not world.thread.is_alive()
        assert world.lifecycle[0][0] == "cache-enter" and world.lifecycle[0][1] > 0
        assert world.lifecycle[1:] == [("cache-exit", 0), ("issuer", 0), ("pool", 0)]
        assert not world.sessions()
    elif case.startswith("inbound-algorithm-"):
        algorithm = case.removeprefix("inbound-algorithm-")
        algorithm = algorithm if algorithm == "none" else algorithm.upper()
        world.assert_denied(world.login(algorithm=algorithm), token_requests=1, jwks_requests=0)
    elif case in {"approved-login", "response-256k", "jwks-32"}:
        world.assert_accepted(world.login())
        assert count(case, "http", "token") == count(case, "http", "jwks") == 1
        assert count(case, "dns-a") == 4
        assert count(case, "http", "discovery") == 2
        assert connection_totals() == {
            "issuer": world.connections_before["issuer"] + 4,
            "decoy": world.connections_before["decoy"],
        }
    elif case == "whole-deadline":
        start = time.monotonic()
        world.assert_denied(world.login(), token_requests=0, jwks_requests=0)
        assert 2.8 <= time.monotonic() - start < 4.5
        assert count(case, "http", "discovery") == 1
    else:
        response = world.login()
        token_expected = 1 if case in {"redirect-token", "redirect-jwks", "jwks-33"} else 0
        jwks_expected = 1 if case in {"redirect-jwks", "jwks-33"} else 0
        world.assert_denied(response, token_requests=token_expected, jwks_requests=jwks_expected)
        if case in {
            "private-address",
            "link-local-address",
            "reserved-address",
            "private-idp-profile",
        }:
            assert count(case, "tcp") == 0
            assert connection_totals() == world.connections_before
        if case == "fresh-private-dns":
            assert count(case, "http", "discovery") == 1 and count(case, "dns-a") == 2
        if case == "wrong-tls-identity":
            assert count(case, "tcp") == count(case, "sni") == 1
            assert count(case, "http") == 0
            assert connection_totals() == {
                "issuer": world.connections_before["issuer"] + 1,
                "decoy": world.connections_before["decoy"],
            }
        if case.startswith("outbound-"):
            assert count(case, "dns-a") == count(case, "dns-aaaa") == count(case, "tcp") == 0
            assert connection_totals() == world.connections_before
    world.stages.append("observed")


def child_main():
    os.umask(0o077)
    sys.path[:0] = [str(PROJECT / "src"), str(PROJECT / "deployment/src")]
    mode = sys.argv[1]
    if mode == "authority":
        assert len(sys.argv) == 3 and sys.argv[2] in {"issuer", "decoy"}
        try:
            serve_authority(sys.argv[2])
        except BaseException as exc:
            write_json(
                RUNTIME_ROOT / (sys.argv[2] + "-failure.json"),
                {
                    "status": "failed",
                    "category": "setup",
                    **diagnostic(exc),
                },
            )
            raise SystemExit(1) from None
        return
    assert mode in {"prepare", "case"}
    case = sys.argv[2] if mode == "case" else None
    assert case is None or case in CASE_IDS
    path = RUNTIME_ROOT / ("prepare-result.json" if case is None else "result-" + case + ".json")
    stages = ["preflight"]
    try:
        gate = sys.argv[3] if mode == "case" else sys.argv[2]
        assert gate == "gate-" + (case or "prepare")
        await_file(RUNTIME_ROOT / gate)
        topology_preflight()
        if mode == "prepare":
            prepare_database()
        else:
            with World(case) as world:
                stages = world.stages
                run_oracle(world)
            write_json(
                path, {"status": "passed", "case": case, "stages": stages, "intervened": False}
            )
    except BaseException as exc:
        if not path.exists():
            write_json(
                path,
                {
                    "status": "failed",
                    "case": case,
                    "stages": stages,
                    "category": "cleanup"
                    if isinstance(exc, OIDCCleanupError)
                    else ("setup" if "frozen" not in stages else "product-oracle"),
                    "intervened": False,
                    **diagnostic(exc),
                },
            )
        # No traceback or exception repr: either can contain OAuth/DB material.
        raise SystemExit(1) from None


if __name__ == "__main__":
    child_main()
