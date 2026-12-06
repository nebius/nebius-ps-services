"""Complete signed synthetic originals, without verification or approval doubles.

All selected bytes are produced locally and cryptographically bound. Non-foundation
payloads and evidence are deliberately synthetic; their integrity is observable,
but this fixture never represents them as qualified releases or passing reports.
"""

import copy
import gzip
import io
import sys
import tarfile
from dataclasses import dataclass, fields
from pathlib import Path

import yaml
from aep_deployment.foundation_chart import CHART, compile_foundation_values
from tests.unit.test_configuration_assembly import configuration, signed
from tests.unit.test_configuration_model_artifacts import install_contents
from tests.unit.test_configuration_references import documents, reseal
from tests.unit.test_foundation_contract import budget_policy

from ai_support import configuration_artifacts, release_compatibility
from ai_support.configuration_source import compile_configuration_source
from ai_support.contracts import DATA, canonical_json, strict_json
from ai_support.deployment_control.foundation_inputs import CHART_FILES, FoundationOriginalInputs
from ai_support.release_artifacts import _CHART_CONFIG, _CHART_LAYER

PROJECT = Path(__file__).resolve().parents[2]
MANIFEST = "application/vnd.oci.image.manifest.v1+json"

IMAGE_CONFIG = "application/vnd.oci.image.config.v1+json"


def _synthetic_context_producer():
    # The synthetic producer lives in the design-validation tool, which is not
    # installed in this environment; resolve it from its source tree.
    tool_source = str(PROJECT / "tools/design-validation/src")
    if tool_source not in sys.path:
        sys.path.insert(0, tool_source)
    from aep_design_validation.predicates.deployment_fixture_support import synthetic_context

    return synthetic_context


def digest(raw):
    import hashlib

    return hashlib.sha256(raw).hexdigest()


def tar_chart(name, members):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:") as output:
        for path, raw in sorted(members.items()):
            info = tarfile.TarInfo(name + "/" + path)
            info.mode, info.size = 0o644, len(raw)
            output.addfile(info, io.BytesIO(raw))
    return gzip.compress(stream.getvalue(), mtime=0)


@dataclass(frozen=True)
class SignedFoundationFixture:
    original: FoundationOriginalInputs
    target: dict
    profile: dict
    artifact_count: int
    instance_count: int


def retain(root: Path, original: FoundationOriginalInputs, target: dict, name: str) -> Path:
    """Retain public synthetic originals as evidence, never as verifier authority."""
    destination = root / name
    destination.mkdir(mode=0o700)
    blobs = []

    def encode(value):
        if type(value) is bytes:
            path = destination / f"{len(blobs):03d}.bin"
            path.write_bytes(value)
            path.chmod(0o400)
            blobs.append(path)
            return {"file": path.name, "sha256": digest(value), "bytes": len(value)}
        if isinstance(value, Path):
            return {"relative_root": str(value.relative_to(root))}
        if type(value) is tuple:
            return [encode(item) for item in value]
        assert type(value) is str
        return value

    inputs = {field.name: encode(getattr(original, field.name)) for field in fields(original)}
    files = {}
    for directory in (original.artifact_root, original.evidence_root):
        for path in sorted(directory.iterdir()):
            assert path.is_file() and not path.is_symlink()
            files[str(path.relative_to(root))] = digest(path.read_bytes())
    index = destination / "index.json"
    index.write_bytes(canonical_json({"inputs": inputs, "target": target, "files": files}))
    index.chmod(0o400)
    return index


def produce(root: Path, application_wheel: Path) -> SignedFoundationFixture:
    """Produce originals only; actual product verifiers remain the test consumers."""
    artifacts_root, evidence_root = root / "artifacts", root / "evidence"
    artifacts_root.mkdir(mode=0o700)
    evidence_root.mkdir(mode=0o700)
    payload_paths, evidence_paths = {}, {}

    def put(raw, media="application/octet-stream"):
        if type(raw) is dict:
            raw = canonical_json(raw)
        identity = digest(raw)
        (artifacts_root / identity).write_bytes(raw)
        payload_paths[identity] = identity
        return {"digest": "sha256:" + identity, "size": len(raw), "mediaType": media}

    def evidence(raw):
        identity = digest(raw)
        (evidence_root / identity).write_bytes(raw)
        evidence_paths[identity] = identity
        return identity

    profile, registry, manifest = documents()
    packaging = (PROJECT / "docs/contracts/packaging.json").read_bytes()
    catalog = (PROJECT / "docs/contracts/deployment.json").read_bytes()
    schema = configuration_artifacts._schemas()[2]
    seed = copy.deepcopy(manifest)
    seed["artifacts"].sort(key=lambda row: row["kind"] != "chart")
    context = _synthetic_context_producer()(
        strict_json(packaging),
        strict_json(catalog),
        seed,
        "external",
        digest(catalog),
        profile=profile,
    )
    spec = profile["spec"]
    for field in ("installation", "namespace_bindings", "services", "integration_profiles"):
        spec[field] = copy.deepcopy(context["selection"][field])
    for operator in spec["installation"]["operators"]:
        operator["owner_id"] = profile["metadata"]["owner"]
    manifest["selected_workload_ids"] = next(iter(context["manifests"].values()))[
        "selected_workload_ids"
    ]
    manifest["configuration_schema_digest"] = digest(schema)
    manifest["packaging_catalog_digest"] = digest(packaging)
    manifest["deployment_catalog_digest"] = digest(catalog)
    assert manifest["upgrade_edges"] == []
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    model_contents = install_contents(registry, manifest)
    permission = (DATA / "human-access.json").read_bytes()
    spec["human_access"]["permission_catalog_digest"] = digest(permission)
    budget = budget_policy()
    budget["deployment_id"] = profile["metadata"]["name"]
    budget_raw = canonical_json(budget)
    spec["project_execution"]["tenant_budget_policy_digest"] = digest(budget_raw)
    for name, version, raw in (
        ("human-permissions", "0.0.94", permission),
        ("tenant-budget", "0.0.96", budget_raw),
    ):
        row = copy.deepcopy(carrier)
        row.update(artifact_id=name, version=version, digest=digest(raw))
        manifest["artifacts"].append(row)

    # Real OCI descriptors bind every local image byte; no image is executed.
    for row in manifest["artifacts"]:
        if row["kind"] == "image":
            config = put({"os": "linux", "architecture": "amd64"}, IMAGE_CONFIG)
            layer = put(("synthetic unexecuted layer:" + row["artifact_id"]).encode())
            row["digest"] = put(
                {"schemaVersion": 2, "mediaType": MANIFEST, "config": config, "layers": [layer]},
                MANIFEST,
            )["digest"][7:]
        elif row["kind"] == "chart":
            if row["catalog_id"] == "chart:aep-foundation":
                members = {name: (CHART / name).read_bytes() for name in CHART_FILES}
                metadata = yaml.safe_load(members["Chart.yaml"])
                row["version"] = metadata["version"]
            else:
                members = {
                    "Chart.yaml": canonical_json(
                        {
                            "apiVersion": "v2",
                            "name": row["name"],
                            "version": row["version"],
                            "appVersion": "synthetic-only",
                        }
                    )
                }
                for name in (
                    "values.yaml",
                    "values.schema.json",
                    "README.md",
                    "templates/_helpers.tpl",
                    "templates/NOTES.txt",
                ):
                    members[name] = b"{}\n"
            archive = put(tar_chart(row["name"], members), _CHART_LAYER)
            row["archive_digest"] = archive["digest"][7:]
            if row["transport"] == "https":
                row["digest"] = row["archive_digest"]
            else:
                config = put({"name": row["name"], "version": row["version"]}, _CHART_CONFIG)
                row["digest"] = put(
                    {
                        "schemaVersion": 2,
                        "mediaType": MANIFEST,
                        "config": config,
                        "layers": [archive],
                    },
                    MANIFEST,
                )["digest"][7:]

    runner = next(
        row for row in manifest["artifacts"] if row["catalog_id"] == "image:aep-agent-runner"
    )
    model_policy = strict_json(model_contents["model-policy"])
    model_policy["runtime_digest"] = runner["digest"]
    model_policy["sdk_policy"]["dependency_closure_sha256"] = digest(
        configuration_artifacts._capture_runtime_lock()
    )
    model_contents["model-policy"] = canonical_json(model_policy)
    for wire in registry["model_wire_contracts"]:
        wire["runtime_digest"] = runner["digest"]
        wire["execution_policy_sha256"] = digest(model_contents["model-policy"])
    reseal(profile, registry, carrier)
    registry_raw = canonical_json(registry)
    blobs = {
        "schema:aep-schema": schema,
        "wheel:aep-python": application_wheel.read_bytes(),
        "registry-v2": registry_raw,
        "human-permissions": permission,
        "tenant-budget": budget_raw,
        **model_contents,
    }
    for row in manifest["artifacts"]:
        if row["kind"] not in {"image", "chart"}:
            raw = blobs.get(
                row["artifact_id"], ("synthetic opaque artifact:" + row["artifact_id"]).encode()
            )
            row["digest"] = put(raw)["digest"][7:]
        for reference in row["evidence"]:
            reference["subject_digest"] = row["digest"]
            reference["digest"] = evidence(
                (
                    "synthetic unqualified evidence:"
                    + row["artifact_id"]
                    + ":"
                    + reference["kind"]
                    + ":"
                    + reference["issuer"]
                ).encode()
            )
            if reference["kind"] == "license":
                row["license_manifest_digest"] = reference["digest"]
    manifest["sbom_digest"] = evidence(b"synthetic unqualified release SBOM")
    acceptance = (PROJECT / "docs/contracts/acceptance.json").read_bytes()
    compatibility = (PROJECT / "docs/contracts/compatibility.json").read_bytes()
    subject = release_compatibility._subject(manifest)
    record = {
        "schema_version": 1,
        "record_id": "synthetic-foundation-originals",
        "scope": "public_artifact_compatibility",
        "subject": subject,
        "acceptance_catalog_digest": digest(acceptance),
        "compatibility_catalog_digest": digest(compatibility),
        "checks": [
            {
                "gate_id": row["id"],
                "acceptance_ids": row["acceptance_ids"],
                "result": "deployment_required",
                "applicability_basis": "Synthetic integrity composition; qualification remains unrun",
                "evidence_refs": [],
            }
            for row in strict_json(compatibility)["gates"]
        ],
    }
    raw_record = release_compatibility._bytes(record)
    manifest["compatibility_record"] = {
        "record_id": record["record_id"],
        "url": "https://example.invalid/synthetic-record",
        "digest": digest(raw_record),
        "subject_digest": digest(release_compatibility._bytes(subject)),
    }
    raw_manifest = canonical_json(manifest)
    public_key, key_digest, bundle = signed(raw_manifest)
    repository = spec["configuration_repositories"][0]
    expected = dict(
        expected_repository_binding_id=repository["binding_id"],
        expected_environment_id=repository["environment_id"],
        expected_deployment_id=profile["metadata"]["name"],
    )
    for key in ("configuration_digest", "release_manifest_digest"):
        del spec[key]
    compiled = compile_configuration_source(
        files=(
            ("application.yaml", canonical_json(profile)),
            ("release.yaml", canonical_json({"release_manifest_digest": digest(raw_manifest)})),
        ),
        raw_manifest=raw_manifest,
        **expected,
    )
    arguments = {}
    configuration(arguments, strict_json(compiled.payload_bytes))
    assembled = strict_json(compiled.payload_bytes)
    assembled["spec"].update(
        configuration_digest=compiled.payload_sha256, release_manifest_digest=digest(raw_manifest)
    )
    plan = context["plan"]
    plan.update(
        deployment_id=profile["metadata"]["name"],
        cluster_binding=spec["cluster_binding"],
        configuration_digest=compiled.payload_sha256,
        release_manifest_digest=digest(raw_manifest),
    )
    for instance in plan["instances"]:
        instance.update(
            cluster_binding=spec["cluster_binding"],
            owner_id=profile["metadata"]["owner"],
            configuration_digest=compiled.payload_sha256,
            release_manifest_digest=digest(raw_manifest),
        )
    for resource in plan["rendered_resources"]:
        resource["cluster_binding"] = spec["cluster_binding"]
    foundation = next(row for row in plan["instances"] if row["unit_id"] == "foundation")
    foundation["values_digest"] = compile_foundation_values(
        profile=assembled, deployment_id=plan["deployment_id"], instance=foundation
    ).sha256
    for role, namespace in spec["namespace_bindings"].items():
        if role != "control":
            plan["rendered_resources"].append(
                dict(
                    cluster_binding=spec["cluster_binding"],
                    api_group="",
                    kind="Namespace",
                    namespace="",
                    name=namespace,
                    owner_instance_id=foundation["instance_id"],
                )
            )
        for kind, group, name in (
            ("ResourceQuota", "", "aep-foundation-quota"),
            ("NetworkPolicy", "networking.k8s.io", "aep-foundation-default-deny"),
        ):
            plan["rendered_resources"].append(
                dict(
                    cluster_binding=spec["cluster_binding"],
                    api_group=group,
                    kind=kind,
                    namespace=namespace,
                    name=name,
                    owner_instance_id=foundation["instance_id"],
                )
            )
    for key in ("configuration_trust_policy",):
        arguments[key] = canonical_json(arguments[key])
    original = FoundationOriginalInputs(
        **arguments,
        raw_registry=registry_raw,
        artifact_bytes_by_id=tuple(sorted(model_contents.items())),
        raw_permission_catalog=permission,
        raw_tenant_budget_policy=budget_raw,
        raw_manifest=raw_manifest,
        release_signature=canonical_json(
            {
                "manifest_digest": digest(raw_manifest),
                "signer_identity": manifest["signer_identity"],
                "bundle_digest": digest(bundle),
                "bundle_url": "https://example.invalid/synthetic-bundle",
            }
        ),
        release_trust_policy=canonical_json(
            {
                "trusted_keys": [
                    {
                        "signer_identity": manifest["signer_identity"],
                        "public_key_digest": key_digest,
                    }
                ]
            }
        ),
        release_public_key_pem=public_key,
        release_bundle_bytes=bundle,
        packaging_catalog_bytes=packaging,
        deployment_catalog_bytes=catalog,
        artifact_root=artifacts_root,
        payload_paths=tuple(sorted(payload_paths.items())),
        evidence_root=evidence_root,
        evidence_paths=tuple(sorted(evidence_paths.items())),
        raw_record=raw_record,
        acceptance_catalog_bytes=acceptance,
        compatibility_catalog_bytes=compatibility,
        historical_manifest_inputs=(),
        raw_plan=canonical_json(plan),
    )
    target = dict(
        deployment_id=plan["deployment_id"],
        environment_id=repository["environment_id"],
        owner_id=profile["metadata"]["owner"],
        cluster_binding=spec["cluster_binding"],
        control_namespace=spec["namespace_bindings"]["control"],
    )
    return SignedFoundationFixture(
        original, target, assembled, len(manifest["artifacts"]), len(plan["instances"])
    )
