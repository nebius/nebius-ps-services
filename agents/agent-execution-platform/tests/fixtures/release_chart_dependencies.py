"""Self-contained signed chart inputs, independent of the product lock encoder.

Signing, dependency declarations and provider locators are declared fixtures.
No Helm, dependency download, repository-origin or runtime qualification occurs.
"""

from __future__ import annotations

import copy
import errno
import gzip
import hashlib
import io
import json
import os
import platform
import secrets
import subprocess
import tarfile
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization

FORMAT = "helm-v3.19.0-v2-exact-packaged-v1"
REPOSITORY = "https://charts.example.invalid/stable"
GENERATED = "2026-01-01T00:00:00.123456789Z"
COSIGN_PINS = {
    ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
    ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
}

# Independently retained Go 1.27.5 encoding/json outputs, not product-derived.
# Encoder SHA256: d7a505b6292c2e2c5b59bd5ec681301ebdd89ee9a41b433db69fb525093f7310
# Input SHA256: eca1dfc80b3fc95e5a4aacc6b38752c08f143d9be0523b618f9773f52a6f3a97
# Output SHA256: 3229be9ee77803108e35a0d0ac09ef075f460bcbaa9f804cda7e3b91bb538864
# Reviewed typed struct order/omitempty and HashReq construction follow:
# https://raw.githubusercontent.com/helm/helm/v3.19.0/pkg/chart/dependency.go
# https://raw.githubusercontent.com/helm/helm/v3.19.0/internal/resolver/resolver.go
# Upstream HTTP control verified against TestHashReq (outside the accepted format):
# https://raw.githubusercontent.com/helm/helm/v3.19.0/internal/resolver/resolver_test.go
# Additional collision vector output SHA256:
# 06b7b6bafe1096a4a0cb25db0322ac42e5fbda716e0876763ce453216303b3ac
# Requested maps retain the original explicit empty fields even though Go's
# output struct omits them; only the hash_input string is the encoder's bytes.
LOCK_VECTORS = json.loads(r"""
{
  "alias-collision": {
    "digest": "sha256:1bf7d2c318f898023775684f45febbd41215c0f27f624283b46f532aaed94100",
    "hash_input": "[[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\",\"alias\":\"left\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\",\"alias\":\"left\"}],[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}]]",
    "locked": [
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ],
    "requested": [
      {
        "alias": "left",
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "alias": "left",
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ]
  },
  "aliases": {
    "digest": "sha256:f8e652ba2cfd61d012eb9d284441cfc605c7431e7d551c522d8c0c44a7446fee",
    "hash_input": "[[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\",\"alias\":\"left\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\",\"alias\":\"right\"}],[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}]]",
    "locked": [
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ],
    "requested": [
      {
        "alias": "left",
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "alias": "right",
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ]
  },
  "empty-options": {
    "digest": "sha256:4b9ec1273c79993ca185e0275e596be2585ac7f4f3e89aac86cf01d514711ba3",
    "hash_input": "[[{\"name\":\"leaf\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}],[{\"name\":\"leaf\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}]]",
    "locked": [
      {
        "name": "leaf",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ],
    "requested": [
      {
        "alias": "",
        "condition": "",
        "enabled": false,
        "import-values": [],
        "name": "leaf",
        "repository": "https://charts.example.invalid/stable",
        "tags": [],
        "version": "1.0.0"
      }
    ]
  },
  "four-aliases": {
    "digest": "sha256:d4c39bb0e185f5402ae583b9bc549632732f7dc71697b8fb7ce4b0ae110c343d",
    "hash_input": "[[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\",\"alias\":\"a\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\",\"alias\":\"b\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\",\"alias\":\"c\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\",\"alias\":\"d\"}],[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"},{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}]]",
    "locked": [
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ],
    "requested": [
      {
        "alias": "a",
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "alias": "b",
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "alias": "c",
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "alias": "d",
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ]
  },
  "full-options": {
    "digest": "sha256:2a47fe6b5a4f6ea8838fce8454099ec57da7108b1938f5f7a0fa898b247e9c43",
    "hash_input": "[[{\"name\":\"leaf\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\",\"condition\":\"feature.enabled\",\"tags\":[\"one\",\"two\"],\"enabled\":true,\"import-values\":[\"plain\",{\"child\":\"source\\u003c\\u0026\\u003e\",\"parent\":\"target\"}],\"alias\":\"picked\"}],[{\"name\":\"leaf\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}]]",
    "locked": [
      {
        "name": "leaf",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ],
    "requested": [
      {
        "alias": "picked",
        "condition": "feature.enabled",
        "enabled": true,
        "import-values": [
          "plain",
          {
            "child": "source<&>",
            "parent": "target"
          }
        ],
        "name": "leaf",
        "repository": "https://charts.example.invalid/stable",
        "tags": [
          "one",
          "two"
        ],
        "version": "1.0.0"
      }
    ]
  },
  "leaf": {
    "digest": "sha256:4b9ec1273c79993ca185e0275e596be2585ac7f4f3e89aac86cf01d514711ba3",
    "hash_input": "[[{\"name\":\"leaf\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}],[{\"name\":\"leaf\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}]]",
    "locked": [
      {
        "name": "leaf",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ],
    "requested": [
      {
        "name": "leaf",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ]
  },
  "middle": {
    "digest": "sha256:ef1a33558888873ba04a683e874063b5dc665f761522066760e214532b18296a",
    "hash_input": "[[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}],[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}]]",
    "locked": [
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ],
    "requested": [
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ]
  },
  "oci-prerelease": {
    "digest": "sha256:61af9b42b2ee9f53adde4c2f1bf3c1fe03b2fc6edfea19dcb3cfa0d3e91dde1b",
    "hash_input": "[[{\"name\":\"leaf\",\"version\":\"1.2.3-rc.1+build.7\",\"repository\":\"oci://registry.example.invalid/public/charts\"}],[{\"name\":\"leaf\",\"version\":\"1.2.3-rc.1+build.7\",\"repository\":\"oci://registry.example.invalid/public/charts\"}]]",
    "locked": [
      {
        "name": "leaf",
        "repository": "oci://registry.example.invalid/public/charts",
        "version": "1.2.3-rc.1+build.7"
      }
    ],
    "requested": [
      {
        "name": "leaf",
        "repository": "oci://registry.example.invalid/public/charts",
        "version": "1.2.3-rc.1+build.7"
      }
    ]
  },
  "ordered-two": {
    "digest": "sha256:c28b88b0f3e39be396e85dcac0b68ea054e798b1bd1b18bd7612804b8d2b4ed3",
    "hash_input": "[[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"},{\"name\":\"leaf\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}],[{\"name\":\"middle\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"},{\"name\":\"leaf\",\"version\":\"1.0.0\",\"repository\":\"https://charts.example.invalid/stable\"}]]",
    "locked": [
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "name": "leaf",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ],
    "requested": [
      {
        "name": "middle",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      },
      {
        "name": "leaf",
        "repository": "https://charts.example.invalid/stable",
        "version": "1.0.0"
      }
    ]
  },
  "upstream-http-control": {
    "digest": "sha256:fb239e836325c5fa14b29d1540a13b7d3ba13151b67fe719f820e0ef6d66aaaf",
    "hash_input": "[[{\"name\":\"alpine\",\"version\":\"0.1.0\",\"repository\":\"http://localhost:8879/charts\"}],[{\"name\":\"alpine\",\"version\":\"0.1.0\",\"repository\":\"http://localhost:8879/charts\"}]]",
    "locked": [
      {
        "name": "alpine",
        "repository": "http://localhost:8879/charts",
        "version": "0.1.0"
      }
    ],
    "requested": [
      {
        "name": "alpine",
        "repository": "http://localhost:8879/charts",
        "version": "0.1.0"
      }
    ]
  }
}
""")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def json_bytes(value):
    """Encode fixture JSON/YAML, never Helm HashReq input."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def vector(name):
    return copy.deepcopy(LOCK_VECTORS[name])


def contract_bytes(name, *, dependency_vector=None, version="1.0.0", first_party=False):
    metadata = {"apiVersion": "v2", "name": name, "version": version}
    if first_party:
        metadata["appVersion"] = "1.0.0"
    if dependency_vector is None:
        return json_bytes(metadata), None
    golden = vector(dependency_vector)
    metadata["dependencies"] = golden["requested"]
    locked = {"generated": GENERATED, "digest": golden["digest"], "dependencies": golden["locked"]}
    return json_bytes(metadata), json_bytes(locked)


def archive_bytes(name, members):
    """Deterministic TAR/gzip; member contents and defects remain exactly supplied."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for relative, content in members:
            entry = tarfile.TarInfo(name + "/" + relative)
            entry.mode = 0o644
            if content is None:
                entry.type = tarfile.DIRTYPE
                entry.mode = 0o755
                archive.addfile(entry)
            else:
                entry.size = len(content)
                archive.addfile(entry, io.BytesIO(content))
    return gzip.compress(buffer.getvalue(), mtime=0)


@dataclass(frozen=True, slots=True)
class Package:
    name: str
    version: str
    origin: str
    chart_yaml: bytes
    chart_lock: bytes | None
    members: tuple[tuple[str, bytes | None], ...]
    archive: bytes


def package(
    name,
    *,
    dependency_vector=None,
    children=(),
    extras=(),
    first_party=False,
    raw_chart_yaml=None,
    raw_chart_lock=None,
    omit_lock=False,
    version="1.0.0",
):
    chart_yaml, chart_lock = contract_bytes(
        name, dependency_vector=dependency_vector, version=version, first_party=first_party
    )
    if raw_chart_yaml is not None:
        chart_yaml = raw_chart_yaml
    if raw_chart_lock is not None:
        chart_lock = raw_chart_lock
    if omit_lock:
        chart_lock = None
    members = [("Chart.yaml", chart_yaml)]
    if chart_lock is not None:
        members.append(("Chart.lock", chart_lock))
    if first_party:
        members.extend(
            (name, b"inert file presence; no rendering proof")
            for name in (
                "values.yaml",
                "values.schema.json",
                "README.md",
                "templates/_helpers.tpl",
                "templates/NOTES.txt",
            )
        )
    members.extend(("charts/" + filename, child.archive) for filename, child in children)
    members.extend(extras)
    return Package(
        name,
        version,
        "first_party" if first_party else "upstream_vendor",
        chart_yaml,
        chart_lock,
        tuple(members),
        archive_bytes(name, members),
    )


def artifact_row(artifact_id, name, version, origin, payload, dependencies, *, kind="chart"):
    identity = digest(payload)
    row = {
        "artifact_id": artifact_id,
        "catalog_id": artifact_id,
        "kind": kind,
        "name": name,
        "version": version,
        "origin": origin,
        "transport": "https",
        "repository": "https://payloads.example.invalid/" + artifact_id.replace(":", "-") + ".tgz",
        "digest_kind": "blob",
        "digest": identity,
        "source_commit": "0" * 40,
        "license_manifest_digest": digest(b"unverified license fixture"),
        "platforms": [],
        "dependencies": list(dependencies),
        "evidence": [
            {
                "kind": "signature",
                "issuer": "release",
                "subject_digest": identity,
                "digest": digest(b"unverified artifact evidence fixture"),
                "url": "https://evidence.example.invalid/unverified",
            }
        ],
    }
    if kind == "chart":
        row["archive_digest"] = identity
    return row


def release_inputs(
    directory, charts, *, build_dependency=False, reverse_inventory=False, transport="https"
):
    """Construct complete catalog/payload originals without authenticating anything."""
    root = directory / "payloads"
    root.mkdir(mode=0o700)
    rows, paths = [], {}

    def put(raw, media):
        identity = digest(raw)
        path = root / identity
        if path.exists():
            assert path.read_bytes() == raw
        else:
            path.write_bytes(raw)
            path.chmod(0o600)
        paths[identity] = identity
        return {"digest": "sha256:" + identity, "size": len(raw), "mediaType": media}

    assert transport in {"https", "oci"}
    for artifact_id, chart, dependencies in charts:
        row = artifact_row(
            artifact_id, chart.name, chart.version, chart.origin, chart.archive, dependencies
        )
        archive = put(chart.archive, "application/vnd.cncf.helm.chart.content.v1.tar+gzip")
        if transport == "oci":
            config = put(
                json_bytes({"name": chart.name, "version": chart.version}),
                "application/vnd.cncf.helm.config.v1+json",
            )
            manifest = put(
                json_bytes({"schemaVersion": 2, "config": config, "layers": [archive]}),
                "application/vnd.oci.image.manifest.v1+json",
            )
            row.update(
                transport="oci",
                digest_kind="oci_manifest",
                digest=manifest["digest"][7:],
                repository="registry.example.invalid/"
                + artifact_id.replace(":", "-")
                + "/"
                + chart.name,
            )
            row["evidence"][0]["subject_digest"] = row["digest"]
        rows.append(row)
    if build_dependency or not charts:
        payload = b"inert build dependency; not a chart package"
        row = artifact_row(
            "wheel:build", "build", "1.0.0", "upstream_vendor", payload, (), kind="wheel"
        )
        rows.append(row)
        (root / row["digest"]).write_bytes(payload)
        (root / row["digest"]).chmod(0o600)
        paths[row["digest"]] = row["digest"]
        if charts:
            rows[0]["dependencies"].append(row["artifact_id"])
    if reverse_inventory:
        rows.reverse()
    packaging = {
        "schema_version": 2,
        "platforms": ["linux/amd64"],
        "pin_authority": "ReleaseManifest",
        "artifacts": [
            {
                "id": row["catalog_id"],
                "kind": row["kind"],
                "origin": row["origin"],
                "name": row["name"],
            }
            for row in rows
        ],
        "workloads": [
            {
                "id": "fixture",
                "condition": "baseline",
                "artifact_ids": [row["catalog_id"] for row in rows],
            }
        ],
    }
    deployment = {
        "schema_version": 1,
        "packaging_catalog": "packaging.json",
        "units": [{"id": "fixture", "workload_ids": ["fixture"]}],
        "excluded_workload_ids": [],
        "required_artifact_dependencies": [],
    }
    packaging_bytes, deployment_bytes, schema_bytes = (
        json_bytes(packaging),
        json_bytes(deployment),
        b"{}",
    )
    manifest = {
        "schema_version": 2,
        "release_id": "chart-dependency-fixture",
        "signer_identity": "chart-dependency-fixture",
        "artifacts": rows,
        "configuration_schema_digest": digest(schema_bytes),
        "packaging_catalog_digest": digest(packaging_bytes),
        "deployment_catalog_digest": digest(deployment_bytes),
        "platforms": ["linux/amd64"],
        "selected_workload_ids": ["fixture"],
        "minimum_supported_data_version": 1,
        "maximum_supported_data_version": 1,
        "upgrade_edges": [],
        "sbom_digest": digest(b"unverified SBOM fixture"),
        "compatibility_record": {
            "record_id": "unverified",
            "digest": digest(b"unverified compatibility fixture"),
            "subject_digest": digest(b"unverified subject fixture"),
            "url": "https://evidence.example.invalid/unverified-compatibility",
        },
    }
    return {
        "raw_manifest": json_bytes(manifest),
        "packaging_catalog_bytes": packaging_bytes,
        "deployment_catalog_bytes": deployment_bytes,
        "configuration_schema_bytes": schema_bytes,
        "artifact_root": root,
        "payload_paths": paths,
    }


def sign_original(arguments, executable):
    """Use the accepted pinned Cosign fixture and remove keys before product verification."""
    tool_bytes = executable.read_bytes()
    assert digest(tool_bytes) == COSIGN_PINS[(platform.system(), platform.machine())]
    with tempfile.TemporaryDirectory(prefix="aep-chart-dependency-signing-") as directory:
        root = Path(directory)
        assert root.stat().st_mode & 0o077 == 0
        tool = root / "cosign"
        tool.write_bytes(tool_bytes)
        tool.chmod(0o500)
        environment = {
            "HOME": str(root),
            "TMPDIR": str(root),
            "PATH": "/usr/bin:/bin",
            "COSIGN_PASSWORD": secrets.token_urlsafe(32),
        }

        def sign(*command):
            result = subprocess.run(
                [str(tool), *command],
                cwd=root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
            if result.returncode:
                raise RuntimeError("Chart dependency signing fixture failed")

        try:
            sign("generate-key-pair", "--output-key-prefix", str(root / "signer"))
            assert (root / "signer.key").stat().st_mode & 0o077 == 0
            source = root / "manifest.json"
            source.write_bytes(arguments["raw_manifest"])
            source.chmod(0o600)
            config = root / "signing-config.json"
            config.write_bytes(
                json_bytes(
                    {
                        "mediaType": "application/vnd.dev.sigstore.signingconfig.v0.2+json",
                        "rekorTlogConfig": {},
                        "tsaConfig": {},
                    }
                )
            )
            config.chmod(0o600)
            sign(
                "sign-blob",
                "--key",
                str(root / "signer.key"),
                "--signing-config",
                str(config),
                "--bundle",
                str(root / "bundle.json"),
                "--yes",
                str(source),
            )
            public_pem = (root / "signer.pub").read_bytes()
            public_der = serialization.load_pem_public_key(public_pem).public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            bundle = (root / "bundle.json").read_bytes()
        finally:
            environment.clear()
    assert not root.exists()
    signer = json.loads(arguments["raw_manifest"])["signer_identity"]
    arguments.update(
        public_key_pem=public_pem,
        bundle_bytes=bundle,
        cosign_executable=executable,
        trust_policy={
            "trusted_keys": [{"signer_identity": signer, "public_key_digest": digest(public_der)}]
        },
        detached_signature={
            "manifest_digest": digest(arguments["raw_manifest"]),
            "bundle_digest": digest(bundle),
            "signer_identity": signer,
            "bundle_url": "https://evidence.example.invalid/manifest-bundle",
        },
    )
    return arguments


def input_snapshot(arguments):
    """Detach every supplied original value, alongside independent payload observations."""
    assert "cancel_event" not in arguments
    return {
        "arguments": copy.deepcopy(arguments),
        "payloads": payload_snapshot(arguments) if "artifact_root" in arguments else {},
    }


def preserved_call(
    operation, arguments, *, cancel_event=None, cancellation_expected=False, **extra
):
    """Check data preservation and the separately supplied cancellation control on every exit."""
    assert "cancel_event" not in arguments and not (arguments.keys() & extra.keys())
    assert type(cancellation_expected) is bool
    event = threading.Event() if cancel_event is None else cancel_event
    assert type(event) is threading.Event
    supplied = {**arguments, **extra}
    before = input_snapshot(supplied)
    try:
        return operation(**supplied, cancel_event=event)
    finally:
        assert input_snapshot(supplied) == before
        assert event.is_set() is cancellation_expected


def payload_snapshot(arguments):
    """Observe exact fixture bytes/stat identities; never repair, refresh or authenticate."""
    root = arguments["artifact_root"]
    result = {}
    for path in sorted(root.iterdir()):
        info = path.stat(follow_symlinks=False)
        result[path.name] = (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
            info.st_nlink,
            digest(path.read_bytes()),
        )
    return result


@contextmanager
def payload_handles(monkeypatch):
    """Observe the unchanged real descriptor owner; cleanup remains product-owned."""
    from ai_support.release_artifacts import _Payloads

    original = _Payloads.__init__
    roots = []

    def observe(self, *args, **kwargs):
        try:
            original(self, *args, **kwargs)
        finally:
            if hasattr(self, "root"):
                roots.append(self.root)

    with monkeypatch.context() as observation:
        observation.setattr(_Payloads, "__init__", observe)
        try:
            yield roots
        finally:
            for descriptor in roots:
                try:
                    os.fstat(descriptor)
                except OSError as error:
                    assert error.errno == errno.EBADF
                else:
                    raise AssertionError("Product retained a payload descriptor")


def assert_result(result, arguments, charts, expected_edges, *, traversals):
    assert result.format_id == FORMAT
    assert result.scope == "authenticated-locked-packaged-chart-closure"
    assert result.artifacts.inventory.manifest.manifest_bytes == arguments["raw_manifest"]
    assert result.qualified_for_runtime is False
    assert result.evidence_verified is False
    assert result.repository_origin_verified is False
    assert result.rendering_verified is False
    assert result.traversed_edge_occurrences == traversals
    assert [row.artifact_id for row in result.charts] == sorted(charts)
    for row in result.charts:
        chart = charts[row.artifact_id]
        assert (row.name, row.version, row.archive_digest) == (
            chart.name,
            chart.version,
            digest(chart.archive),
        )
        assert row.chart_yaml_sha256 == digest(chart.chart_yaml)
        assert row.chart_lock_sha256 == (
            None if chart.chart_lock is None else digest(chart.chart_lock)
        )
        assert row.lock_digest == (
            None if chart.chart_lock is None else json.loads(chart.chart_lock)["digest"]
        )
    assert [
        (
            edge.parent_artifact_id,
            edge.declaration_index,
            edge.dependency_name,
            edge.effective_name,
            edge.version,
            edge.repository_declaration_sha256,
            edge.child_artifact_id,
            edge.child_archive_digest,
            edge.member_path,
        )
        for edge in result.edges
    ] == expected_edges
    assert (result.inspected_bytes, result.inspected_members) == inspection_cost(charts.values())


def edge(parent, index, child_id, child, member_path, *, alias=None, repository=REPOSITORY):
    return (
        parent,
        index,
        child.name,
        alias or child.name,
        child.version,
        digest(repository.encode()),
        child_id,
        digest(child.archive),
        member_path,
    )


def inspection_cost(charts):
    """Independent fixture-byte accounting; repeated archive bytes are parsed once."""
    distinct = {digest(chart.archive): chart for chart in charts}
    return (
        sum(
            len(chart.archive)
            + len(gzip.decompress(chart.archive))
            + sum(len(content) for _, content in chart.members if content is not None)
            for chart in distinct.values()
        ),
        sum(len(chart.members) for chart in distinct.values()),
    )
