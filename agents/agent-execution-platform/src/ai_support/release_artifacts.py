"""Exact local payload closure and chart structure; no extraction or qualification."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path

from ai_support.chart_archives import MAX_COMPRESSED, ChartInspector
from ai_support.configuration import safe_path
from ai_support.contracts import strict_json
from ai_support.image_layer_digests import LayerDigests
from ai_support.release_inventory import VerifiedReleaseInventory, verify_release_inventory

_INDEX = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
_MANIFEST = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
_IMAGE_CONFIG = {
    "application/vnd.oci.image.config.v1+json",
    "application/vnd.docker.container.image.v1+json",
}
_CHART_CONFIG = "application/vnd.cncf.helm.config.v1+json"
_CHART_LAYER = "application/vnd.cncf.helm.chart.content.v1.tar+gzip"
_MAX_BLOB = 4 * 1024**3
_MAX_TOTAL = 16 * 1024**3
_MAX_OBJECTS = 2048
_MAX_JSON = 1024**2
_MAX_METADATA = 16 * 1024**2


@dataclass(frozen=True, slots=True)
class VerifiedReleaseArtifacts:
    """Observations of supplied files, never authority to use their paths later."""

    inventory: VerifiedReleaseInventory
    payload_digests: tuple[str, ...]
    selected_image_manifests: tuple[tuple[str, str], ...]
    payload_bytes: int
    verified_chart_structures: tuple[tuple[str, str], ...]
    verified_image_layers: tuple[tuple[str, int, str, str], ...]
    image_layer_bytes: int
    scope: str = "local-payload-descriptor-chart-structure-and-image-digests"
    layer_diff_ids_verified: bool = True
    evidence_verified: bool = False
    archive_contents_verified: bool = False
    qualified_for_runtime: bool = False


def _descriptor(value):
    if (
        type(value) is not dict
        or type(value.get("digest")) is not str
        or re.fullmatch(r"sha256:[a-f0-9]{64}", value["digest"]) is None
        or type(value.get("size")) is not int
        or not 0 <= value["size"] <= _MAX_BLOB
        or type(value.get("mediaType")) is not str
        or not 0 < len(value["mediaType"]) <= 255
    ):
        raise ValueError("payload_descriptor")
    return value["digest"][7:], value["size"], value["mediaType"]


class _Payloads:
    def __init__(self, root, paths):
        if type(paths) is not dict or not 0 < len(paths) <= _MAX_OBJECTS:
            raise ValueError("payload_paths")
        self.paths = {}
        for digest, path in paths.items():
            if (
                type(digest) is not str
                or re.fullmatch(r"[a-f0-9]{64}", digest) is None
                or type(path) is not str
                or not 0 < len(path) <= 4096
            ):
                raise ValueError("payload_paths")
            self.paths[digest] = safe_path(path)
        self.root = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.sizes = {}
        self.metadata = {}
        self.total = 0
        self.metadata_total = 0
        self.visits = 0
        self.deadline = time.monotonic() + 120

    def read(self, digest, size=None, *, metadata=False, archive=False, consume=None):
        if time.monotonic() > self.deadline:
            raise ValueError("payload_deadline")
        if (
            digest in self.sizes
            and (not metadata or digest in self.metadata)
            and not archive
            and consume is None
        ):
            if size is not None and self.sizes[digest] != size:
                raise ValueError("payload_size")
            return self.metadata.get(digest)
        path = self.paths.get(digest)
        if path is None:
            raise ValueError("payload_missing")
        descriptor = os.dup(self.root)
        try:
            for part in path.parts[:-1]:
                child = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor
                )
                os.close(descriptor)
                descriptor = child
            leaf = os.open(
                path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor
            )
            with os.fdopen(leaf, "rb") as stream:
                before = os.fstat(stream.fileno())
                limit = _MAX_JSON if metadata else MAX_COMPRESSED if archive else _MAX_BLOB
                if (
                    not stat.S_ISREG(before.st_mode)
                    or before.st_mode & 0o111
                    or before.st_size > limit
                ):
                    raise ValueError("payload_file")
                if size is not None and before.st_size != size:
                    raise ValueError("payload_size")
                if digest not in self.sizes and self.total + before.st_size > _MAX_TOTAL:
                    raise ValueError("payload_total")
                if metadata and self.metadata_total + before.st_size > _MAX_METADATA:
                    raise ValueError("payload_metadata_total")
                hasher, count, chunks = hashlib.sha256(), 0, []
                while chunk := stream.read(_MAX_JSON):
                    count += len(chunk)
                    if count > limit or time.monotonic() > self.deadline:
                        raise ValueError("payload_limit")
                    hasher.update(chunk)
                    if consume is not None:
                        consume(chunk)
                    if metadata or archive:
                        chunks.append(chunk)
                after = os.fstat(stream.fileno())
                if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_size,
                    after.st_mtime_ns,
                    after.st_ctime_ns,
                ) or count != before.st_size:
                    raise ValueError("payload_changed")
                if hasher.hexdigest() != digest:
                    raise ValueError("payload_digest")
                if digest not in self.sizes:
                    self.total += count
                self.sizes[digest] = count
                if metadata:
                    self.metadata[digest] = strict_json(b"".join(chunks))
                    self.metadata_total += count
                if archive:
                    return b"".join(chunks)
                return self.metadata.get(digest)
        finally:
            os.close(descriptor)

    def descriptor(self, value, *, metadata=False):
        digest, size, _ = _descriptor(value)
        return self.read(digest, size, metadata=metadata)


def _oci(payloads, digest, layer_digests, observations, *, expected=None, size=None, depth=0):
    """Verify every retained descriptor; return image leaves in index order."""
    payloads.visits += 1
    if depth > 16 or payloads.visits > 8192:
        raise ValueError("payload_graph_depth")
    body = payloads.read(digest, size, metadata=True)
    if (
        type(body) is not dict
        or type(body.get("schemaVersion")) is not int
        or body["schemaVersion"] != 2
    ):
        raise ValueError("payload_manifest")
    media = body.get("mediaType", expected)
    if "mediaType" in body and type(media) is not str:
        raise ValueError("payload_media_type")
    if media is None:
        media = (
            "application/vnd.oci.image.index.v1+json"
            if "manifests" in body
            else "application/vnd.oci.image.manifest.v1+json"
        )
    if expected is not None and media != expected:
        raise ValueError("payload_media_type")
    if media in _INDEX:
        rows = body.get("manifests")
        if (
            type(rows) is not list
            or not rows
            or len(rows) > 500
            or "config" in body
            or "layers" in body
        ):
            raise ValueError("payload_index")
        leaves = []
        for row in rows:
            child, length, child_media = _descriptor(row)
            if child_media not in _INDEX | _MANIFEST:
                raise ValueError("payload_media_type")
            children = _oci(
                payloads,
                child,
                layer_digests,
                observations,
                expected=child_media,
                size=length,
                depth=depth + 1,
            )
            platform = row.get("platform")
            if platform is not None:
                if type(platform) is not dict or any(
                    type(platform.get(key)) is not str for key in ("os", "architecture")
                ):
                    raise ValueError("payload_platform")
                if any(
                    (os_name, arch) != (platform["os"], platform["architecture"])
                    for _, os_name, arch in children
                ):
                    raise ValueError("payload_platform")
            leaves.extend(children)
        return leaves
    if media not in _MANIFEST or "manifests" in body:
        raise ValueError("payload_media_type")
    config = body.get("config")
    _, _, config_media = _descriptor(config)
    configuration = payloads.descriptor(
        config, metadata=config_media in _IMAGE_CONFIG | {_CHART_CONFIG}
    )
    layers = body.get("layers")
    if type(layers) is not list or len(layers) > 500:
        raise ValueError("payload_layers")
    if config_media in _IMAGE_CONFIG:
        if type(configuration) is not dict or any(
            type(configuration.get(key)) is not str for key in ("os", "architecture")
        ):
            raise ValueError("payload_platform")
        rootfs = configuration.get("rootfs")
        if (
            type(rootfs) is not dict
            or rootfs.get("type") != "layers"
            or type(rootfs.get("diff_ids")) is not list
            or len(rootfs["diff_ids"]) != len(layers)
        ):
            raise ValueError("payload_rootfs")
        for index, (layer, diff_id) in enumerate(zip(layers, rootfs["diff_ids"], strict=True)):
            layer_digest, length, media_type = _descriptor(layer)

            # Bind each callback now; it never escapes the synchronous verifier.
            def read(*, consume, layer_digest=layer_digest, length=length):
                return payloads.read(layer_digest, length, consume=consume)

            layer_digests.verify(layer_digest, media_type, diff_id, read)
            # Even a cached DiffID must agree with each descriptor's declared size.
            payloads.descriptor(layer)
            observations.add((digest, index, layer_digest, diff_id))
        return [(digest, configuration["os"], configuration["architecture"])]
    for layer in layers:
        payloads.descriptor(layer)
    return []


def verify_release_artifacts(
    *,
    raw_manifest: bytes,
    detached_signature,
    trust_policy,
    public_key_pem: bytes,
    bundle_bytes: bytes,
    cosign_executable: Path,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    configuration_schema_bytes: bytes,
    artifact_root: Path,
    payload_paths: dict[str, str],
) -> VerifiedReleaseArtifacts:
    """Authenticate inventory, then hash its local blobs and OCI descriptor closure.

    Paths map bare SHA-256 digests to root-relative files. Descriptor URLs and
    embedded data are never used. All declared artifacts and index children must
    be present locally. Hashing never extracts, executes or qualifies payloads.
    """
    inventory = verify_release_inventory(
        raw_manifest=raw_manifest,
        detached_signature=detached_signature,
        trust_policy=trust_policy,
        public_key_pem=public_key_pem,
        bundle_bytes=bundle_bytes,
        cosign_executable=cosign_executable,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        configuration_schema_bytes=configuration_schema_bytes,
    )
    manifest = strict_json(inventory.manifest.manifest_bytes)
    payloads = None
    selected, charts, image_layers = [], [], set()
    try:
        payloads = _Payloads(artifact_root, payload_paths)
        inspector = ChartInspector(payloads.deadline)
        layer_digests = LayerDigests(payloads.deadline)
        for artifact in manifest["artifacts"]:
            digest = artifact["digest"]
            if artifact["digest_kind"] == "blob":
                payloads.read(digest)
                if artifact["kind"] == "chart":
                    inspector.inspect(payloads.read(digest, archive=True), artifact)
                    charts.append((artifact["artifact_id"], artifact["archive_digest"]))
                continue
            leaves = _oci(payloads, digest, layer_digests, image_layers)
            if artifact["kind"] == "image":
                matches = [
                    child
                    for child, os_name, arch in leaves
                    if (os_name, arch) == ("linux", "amd64")
                ]
                if not matches:
                    raise ValueError("payload_platform")
                selected.append((artifact["artifact_id"], matches[0]))
            if artifact["kind"] == "chart":
                body = payloads.metadata[digest]
                if "manifests" in body or body["config"]["mediaType"] != _CHART_CONFIG:
                    raise ValueError("payload_chart")
                config = payloads.descriptor(body["config"], metadata=True)
                if type(config) is not dict or (config.get("name"), config.get("version")) != (
                    artifact["name"],
                    artifact["version"],
                ):
                    raise ValueError("payload_chart")
                archives = [layer for layer in body["layers"] if layer["mediaType"] == _CHART_LAYER]
                if (
                    len(archives) != 1
                    or archives[0]["digest"] != "sha256:" + artifact["archive_digest"]
                ):
                    raise ValueError("payload_chart_archive")
                inspector.inspect(payloads.read(artifact["archive_digest"], archive=True), artifact)
                charts.append((artifact["artifact_id"], artifact["archive_digest"]))
        return VerifiedReleaseArtifacts(
            inventory,
            tuple(sorted(payloads.sizes)),
            tuple(sorted(selected)),
            payloads.total,
            tuple(sorted(charts)),
            tuple(sorted(image_layers)),
            layer_digests.expanded,
        )
    except OSError as exc:
        raise ValueError("payload_file") from exc
    finally:
        if payloads is not None:
            os.close(payloads.root)
