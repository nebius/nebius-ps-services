"""Disposable services, declared product policy application, independent requests.

The fixture owns empty infrastructure and credential material. Product code owns
SQL grants, migrations, pool configuration and object policy content. Installing
that generated policy is part of the declared deployment workflow. Assertions
never supply missing permissions. This local fixture does not qualify CNPG/HA,
physical restore, production pooler versions or a production S3 implementation.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import secrets
import time
import uuid
from pathlib import Path

BUCKET = "aep-domain-fixture"
image_spec = importlib.util.spec_from_file_location(
    "aep_domain_image", Path(__file__).with_name("domain_image") / "prepare.py"
)
assert image_spec is not None and image_spec.loader is not None
image_preparation = importlib.util.module_from_spec(image_spec)
image_spec.loader.exec_module(image_preparation)
spec = importlib.util.spec_from_file_location(
    "aep_domain_foundation", Path(__file__).with_name("foundation.py")
)
assert spec is not None and spec.loader is not None
foundation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(foundation)
docker, protected_file = foundation.docker, foundation.protected_file


def object_access_denied(result, target):
    """Decode the pinned mc JSON error without accepting transport failures."""
    if result.returncode == 0:
        return False
    try:
        rows = [json.loads(line) for line in (result.stdout + result.stderr).splitlines() if line]
    except ValueError:
        return False
    if not rows or any(not isinstance(row, dict) for row in rows):
        return False
    errors = [row for row in rows if row.get("status") == "error"]
    if not errors:
        return False
    expected_path = "http://127.0.0.1:9000/" + target.split("/", 1)[1]
    for row in errors:
        error = row.get("error")
        cause = error.get("cause") if isinstance(error, dict) else None
        detail = cause.get("error") if isinstance(cause, dict) else None
        if not isinstance(detail, dict):
            return False
        if detail.get("Code") == "AccessDenied" and detail.get("BucketName") == BUCKET:
            continue
        # mc converts S3 object AccessDenied into PathInsufficientPermission;
        # listing retains the original S3 error. Match that exact translation.
        if detail != {"Path": expected_path} or cause.get("message") != (
            "Insufficient permissions to access this path `" + expected_path + "`"
        ):
            return False
    return True


class DomainServices:
    def __init__(self, database):
        self.database = database
        self.owner = "aep-domains-" + uuid.uuid4().hex
        self.network = None
        self.proxy_network = None
        self.containers = []
        self.image = None
        self.pooled_urls = {}
        self.configurations = {}
        self.directory = database.directory / "domain-services"
        self.directory.mkdir(mode=0o700)
        self.product = importlib.import_module("aep_deployment.domain_storage")

    def launch(self, suffix, directory, *arguments, environment=None, memory="128m"):
        name = self.owner + "-" + suffix
        options = [
            "run",
            "--detach",
            "--pull=never",
            "--name",
            name,
            "--label",
            "aep.domain.owner=" + self.owner,
            "--network",
            self.network,
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--memory",
            memory,
            "--cpus",
            "0.5",
            "--pids-limit",
            "64",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=16m",
            "--mount",
            f"type=bind,src={directory},dst=/fixture",
        ]
        if environment:
            options += ["--env-file", str(environment)]
        if suffix == "s3":
            data = directory / "data"
            data.mkdir(mode=0o700)
            options += ["--mount", f"type=bind,src={data},dst=/data"]
        # Register the unique name before launch; ambiguous CLI completion is
        # resolved by the exact owner label during cleanup.
        self.containers.append(name)
        docker(*options, self.image, *arguments)
        return name

    def launch_proxy(self, suffix, target):
        """Expose one TCP stream without giving service containers a gateway.

        Docker does not initially publish ports on internal-only endpoints.
        This fixture relay has no credential mounts or payload logging and
        cannot replace any product authentication, pool reset or SQL checks.
        """
        name = self.owner + "-" + suffix + "-proxy"
        self.containers.append(name)
        docker(
            "create",
            "--pull=never",
            "--name",
            name,
            "--label",
            "aep.domain.owner=" + self.owner,
            "--network",
            self.proxy_network,
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--memory",
            "64m",
            "--cpus",
            "0.5",
            "--pids-limit",
            "64",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--publish",
            "127.0.0.1::6432",
            self.image,
            "socat",
            "TCP-LISTEN:6432,bind=0.0.0.0,reuseaddr,fork",
            "TCP:" + target + ":6432",
        )
        docker("network", "connect", self.network, name)
        docker("start", name)
        return name

    def __enter__(self):
        try:
            from psycopg.conninfo import conninfo_to_dict, make_conninfo

            self.image = image_preparation.require_image()
            self.network = self.owner
            docker(
                "network",
                "create",
                "--internal",
                "--label",
                "aep.domain.owner=" + self.owner,
                self.network,
            )
            docker(
                "network",
                "connect",
                "--alias",
                "postgres",
                self.network,
                self.database.container_id,
            )
            self.proxy_network = self.owner + "-proxies"
            docker(
                "network",
                "create",
                "--label",
                "aep.domain.owner=" + self.owner,
                "--opt",
                "com.docker.network.bridge.host_binding_ipv4=127.0.0.1",
                self.proxy_network,
            )
            for domain, binding in self.database.bindings.items():
                folder = self.directory / domain
                folder.mkdir(mode=0o700)
                config = self.product.render_pooler(
                    binding,
                    upstream_host="postgres",
                    upstream_port=5432,
                    auth_file="/fixture/users.txt",
                )
                self.configurations[domain] = config
                protected_file(folder / "pgbouncer.ini", config.encode())
                credential = self.database.credential_files[
                    binding["runtime_secret_ref"]
                ].read_text()
                protected_file(
                    folder / "users.txt", f'"{binding["runtime_role"]}" "{credential}"\n'.encode()
                )
                container = self.launch(domain, folder, "pgbouncer", "/fixture/pgbouncer.ini")
                proxy = self.launch_proxy(domain, container)
                ports = json.loads(
                    docker(
                        "inspect",
                        "--format",
                        '{{json (index .NetworkSettings.Ports "6432/tcp")}}',
                        proxy,
                    ).stdout
                )
                assert len(ports) == 1 and ports[0]["HostIp"] == "127.0.0.1"
                parameters = conninfo_to_dict(self.database.runtime_urls[binding["database_name"]])
                parameters["port"] = ports[0]["HostPort"]
                self.pooled_urls[domain] = make_conninfo(**parameters)
            self.start_objects()
            return self
        except BaseException:
            self.close()
            raise

    def start_objects(self):
        folder = self.directory / "s3"
        folder.mkdir(mode=0o700)
        root_key, root_secret = "fixture-admin", secrets.token_urlsafe(40)
        environment = folder / "server.env"
        protected_file(
            environment,
            f"MINIO_ROOT_USER={root_key}\nMINIO_ROOT_PASSWORD={root_secret}\nMINIO_BROWSER=off\n".encode(),
        )
        self.s3 = self.launch(
            "s3",
            folder,
            "minio",
            "server",
            "/data",
            "--address",
            ":9000",
            environment=environment,
            memory="512m",
        )
        config = folder / "mc"
        config.mkdir(mode=0o700)
        aliases = {
            "admin": {
                "url": "http://127.0.0.1:9000",
                "accessKey": root_key,
                "secretKey": root_secret,
                "api": "S3v4",
                "path": "auto",
            }
        }
        self.object_credentials = {
            domain: ("fixture-" + domain, secrets.token_urlsafe(40))
            for domain in self.database.bindings
        }
        for domain, (access, secret) in self.object_credentials.items():
            aliases[domain] = {
                "url": "http://127.0.0.1:9000",
                "accessKey": access,
                "secretKey": secret,
                "api": "S3v4",
                "path": "auto",
            }
        protected_file(
            config / "config.json", json.dumps({"version": "10", "aliases": aliases}).encode()
        )
        deadline = time.monotonic() + 30
        while self.mc("ready", "admin", check=False).returncode:
            if time.monotonic() >= deadline:
                raise RuntimeError("Owned object fixture did not become ready")
            time.sleep(0.2)
        self.mc("mb", "admin/" + BUCKET)
        policies = self.product.render_object_policies(self.database.bindings, bucket=BUCKET)
        assert set(policies) == set(self.database.bindings)
        for domain, policy in policies.items():
            protected_file(folder / (domain + ".json"), json.dumps(policy).encode())
            access, secret = self.object_credentials[domain]
            # External administrator adapter is explicitly part of the declared
            # deployment workflow; policy is not authored by the test fixture.
            self.mc("admin", "user", "add", "--", "admin", access, secret)
            self.mc("admin", "policy", "create", "admin", domain, "/fixture/" + domain + ".json")
            self.mc("admin", "policy", "attach", "admin", domain, "--user", access)
        protected_file(folder / "payload", b"independent-domain-object\n")

    def mc(self, *arguments, check=True):
        result = docker(
            "exec", self.s3, "mc", "--config-dir", "/fixture/mc", "--json", *arguments, check=False
        )
        if check and result.returncode:
            raise RuntimeError("Declared object fixture operation failed")
        return result

    def assert_object_denied(self, *arguments):
        result = self.mc(*arguments, check=False)
        assert object_access_denied(result, arguments[-1])

    def close(self):
        for container in reversed(self.containers):
            ids = docker(
                "ps",
                "-aq",
                "--filter",
                "name=^/" + container + "$",
                "--filter",
                "label=aep.domain.owner=" + self.owner,
            ).stdout.splitlines()
            if not ids:
                continue
            assert len(ids) == 1
            docker("stop", "--time", "10", container)
            docker("rm", "--volumes", container)
            assert not docker("ps", "-aq", "--filter", "name=^/" + container + "$").stdout.strip()
        self.containers.clear()
        for network in (self.proxy_network, self.network):
            if not network:
                continue
            found = docker(
                "network",
                "ls",
                "-q",
                "--filter",
                "name=^" + network + "$",
                "--filter",
                "label=aep.domain.owner=" + self.owner,
            ).stdout.strip()
            if found:
                if network == self.network:
                    attached = json.loads(
                        docker(
                            "network", "inspect", "--format", "{{json .Containers}}", network
                        ).stdout
                    )
                    if self.database.container_id in (attached or {}):
                        docker("network", "disconnect", network, self.database.container_id)
                docker("network", "rm", network)
                assert not docker(
                    "network", "ls", "-q", "--filter", "name=^" + network + "$"
                ).stdout.strip()
        self.proxy_network = None
        self.network = None
        self.pooled_urls.clear()
        if hasattr(self, "object_credentials"):
            self.object_credentials.clear()

    def __exit__(self, *_):
        self.close()
