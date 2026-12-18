"""Complete signed synthetic originals, without verification or approval doubles.

All selected bytes are produced locally and cryptographically bound. This fixture
claims integrity only, including deliberately synthetic unexecuted wheel bytes. Non-product
payloads and evidence are deliberately synthetic; their integrity is observable,
but this fixture never represents them as qualified releases or passing reports.
"""

import copy
import gzip
import io
import json
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path

import yaml
from aep_deployment.product_chart import CHART, compile_product_values
from tests.unit.test_configuration_assembly import configuration, signed
from tests.unit.test_configuration_model_artifacts import install_contents
from tests.unit.test_configuration_references import documents, mcp_documents, reseal
from tests.unit.test_foundation_contract import budget_policy

from ai_support import configuration_artifacts, release_compatibility
from ai_support.configuration_source import compile_configuration_source
from ai_support.contracts import DATA, canonical_json, strict_json
from ai_support.deployment_control.installation_inputs import InstallationOriginalInputs
from ai_support.deployment_control.installation_verification import (
    CHART_FILES,
    ProductPreviewSelection,
)
from ai_support.release_artifacts import _CHART_CONFIG, _CHART_LAYER

PROJECT = Path(__file__).resolve().parents[2]
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
IMAGE_CONFIG = "application/vnd.oci.image.config.v1+json"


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
class SignedProductPreviewFixture:
    original: InstallationOriginalInputs
    selection: ProductPreviewSelection
    profile: dict
    artifact_count: int
    release_count: int
    source_files: tuple[tuple[str, bytes], ...]


def _mcp_review_declarations(profile, registry, manifest):
    """Static source declarations only; no future identity or connection is invented."""
    _, declared, _ = mcp_documents()
    server = declared["mcp_servers"][0]
    tool = declared["tools"][0]
    binding = "connection-review-destination"
    profile["spec"]["services"].append(
        {
            "binding_id": binding,
            "kind": "mcp",
            "endpoint": "https://mcp.example.invalid",
            "secret_refs": [],
            "scope_profile_id": "declared-mcp-scope",
            "capability_profile_id": "declared-mcp-capability",
            "residency": "local-fixture",
        }
    )
    schema = next(row for row in manifest["artifacts"] if row["artifact_id"] == "schema:aep-schema")
    identity = "mcp-review-object-schema"
    raw = canonical_json({"type": "object"})
    schema_digest = digest(raw)
    artifact = copy.deepcopy(schema)
    artifact.update(artifact_id=identity, version="0.0.106", digest=schema_digest)
    manifest["artifacts"].append(artifact)
    blobs = {identity: raw}
    for owner, fields in (
        (server, ("configuration_schema",)),
        (tool, ("input_schema", "output_schema")),
    ):
        for field in fields:
            owner[field + "_artifact_id"] = identity
            owner[field + "_digest"] = schema_digest
    metadata = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "policy:aep-policy"
    )
    metadata_raw = ("synthetic opaque artifact:" + metadata["artifact_id"]).encode()
    tool.update(
        model_metadata_artifact_id=metadata["artifact_id"],
        model_metadata_digest=digest(metadata_raw),
    )
    auth = declared["authentication_profiles"][0]
    auth.update(profile_id="connection-review-key", allowed_destination_binding_ids=[binding])
    anonymous = copy.deepcopy(auth)
    anonymous.update(
        profile_id="connection-review-none",
        auth_profile="none",
        credential_scheme="none",
        identity_verifier_id=None,
    )
    registry.update(mcp_servers=[server], tools=[tool], authentication_profiles=[auth, anonymous])
    assert profile["spec"]["integration_profiles"] == []
    return blobs


def _native_review_declarations(profile, registry):
    """Declare auth/destinations before signing; runtime native rows come from HTTP."""
    for kind in ("git", "provider_api", "oci_registry", "helm_repository"):
        binding = "native-review-" + kind + "-destination"
        profile["spec"]["services"].append(
            {
                "binding_id": binding,
                "kind": "site",
                "endpoint": "https://native-" + kind.replace("_", "-") + ".example.invalid",
                "secret_refs": [],
                "scope_profile_id": "declared-native-scope",
                "capability_profile_id": "declared-native-capability",
                "residency": "local-fixture",
            }
        )
        modes = (
            ("none", "service_api_key", "ssh_key") if kind == "git" else ("none", "service_api_key")
        )
        for mode in modes:
            registry["authentication_profiles"].append(
                {
                    "profile_id": "native-review-" + kind + "-" + mode,
                    "target": {"kind": kind, "definition_id": "native-review-" + kind},
                    "auth_profile": mode,
                    "credential_scheme": {
                        "none": "none",
                        "service_api_key": "bearer_api_key",
                        "ssh_key": "ssh_private_key",
                    }[mode],
                    "identity_verifier_id": None
                    if mode == "none"
                    else "unqualified-native-verifier",
                    "issuer_binding_id": None,
                    "client_registration": "none",
                    "allowed_destination_binding_ids": [binding],
                    "allowed_resource_ids": [],
                    "scope_ceiling": [],
                    "refresh_policy": "none",
                    "qualification_evidence_ref": "unqualified-native-auth-evidence",
                }
            )
    assert profile["spec"].get("native_resource_reviews", []) == []


def produce(
    root: Path,
    *,
    configuration_repository=None,
    configuration_service=None,
    journal_service=None,
    application_wheel=None,
    local_enrollment=False,
    mcp_review=False,
    native_review=False,
    project_partitions=None,
) -> SignedProductPreviewFixture:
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

    # Original-input setup, not a substitute verifier or expected render.
    code = """from tests.unit.installation_fixtures import fixture
from tests.unit.product_chart_fixtures import product_request
import json
r = fixture(compile_values=False)
print(json.dumps(dict(profile=r['profile'], manifest=json.loads(r['raw_manifest']),
    plan=r['plan'], owners=r['expected_release_owners'],
    values={k:v.decode() for k,v in r['values_by_release'].items()},
    runtimes={x['release_instance_id']:product_request(r,x['release_instance_id'])['runtime_inputs']
              for x in r['plan']['releases'] if x['chart_id']=='chart:aep'})))
"""
    blueprint = json.loads(
        subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=PROJECT / "deployment",
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
    )
    profile, registry, predecessor = documents()
    manifest = blueprint["manifest"]
    manifest["artifacts"].append(
        copy.deepcopy(
            next(row for row in predecessor["artifacts"] if row["artifact_id"] == "registry-v2")
        )
    )
    packaging = (PROJECT / "docs/contracts/packaging.json").read_bytes()
    catalog = (PROJECT / "docs/contracts/deployment.json").read_bytes()
    schema = configuration_artifacts._schemas()[2]
    spec = profile["spec"]
    # This fixture installs the actual Application migration owner. Bind its
    # canonical ledger before compiling and signing the configuration originals.
    spec["domain_databases"]["application"]["migration_ledger"] = "aep.application_migrations"
    spec["application_service_database_binding"]["domain_binding_sha256"] = digest(
        canonical_json(spec["domain_databases"]["application"])
    )
    # The blueprint supplies installation bindings; documents() owns this
    # positive graph's explicit model service closure. Keep both before signing.
    model_bindings = {row["binding_id"] for row in spec["model_profiles"]}
    model_services = [
        copy.deepcopy(row) for row in spec["services"] if row["binding_id"] in model_bindings
    ]
    assert {row["binding_id"] for row in model_services} == model_bindings
    for name in ("installation", "namespace_bindings", "services", "integration_profiles"):
        spec[name] = copy.deepcopy(blueprint["profile"]["spec"][name])
    assert not model_bindings.intersection(row["binding_id"] for row in spec["services"])
    spec["services"].extend(model_services)
    if configuration_repository is not None:
        spec["configuration_repositories"] = [copy.deepcopy(configuration_repository)]
    if configuration_service is not None:
        matches = [
            index
            for index, service in enumerate(spec["services"])
            if service["binding_id"] == configuration_service["binding_id"]
        ]
        assert len(matches) == 1
        spec["services"][matches[0]] = copy.deepcopy(configuration_service)
    if journal_service is not None:
        assert journal_service["binding_id"] not in {
            service["binding_id"] for service in spec["services"]
        }
        spec["services"].append(copy.deepcopy(journal_service))
        spec["recovery"]["journal_binding_id"] = journal_service["binding_id"]
    if local_enrollment:
        spec["human_access"]["bootstrap_secret_ref"] = {
            "namespace_ref": "control",
            "secret_name": "initial-bootstrap",
            "key": "bundle",
            "consumer_id": "local-operator",
        }
    manifest["configuration_schema_digest"] = digest(schema)
    manifest["packaging_catalog_digest"] = digest(packaging)
    manifest["deployment_catalog_digest"] = digest(catalog)
    assert manifest["upgrade_edges"] == []
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    model_contents = install_contents(registry, manifest)
    permission = (DATA / "current-human-access.json").read_bytes()
    spec["human_access"]["permission_catalog_digest"] = digest(permission)
    budget = budget_policy()
    budget["deployment_id"] = profile["metadata"]["name"]
    if project_partitions is not None:
        budget["project_partitions"] = copy.deepcopy(project_partitions)
        from ai_support.configuration_project_partitions import validate_project_partition_policy

        validate_project_partition_policy(canonical_json(budget))
    budget_raw = canonical_json(budget)
    spec["project_execution"]["tenant_budget_policy_digest"] = digest(budget_raw)
    from tests.fixtures.global_budget import global_budget_policy

    global_raw = canonical_json(global_budget_policy(budget))
    spec["project_execution"]["global_budget_policy_digest"] = digest(global_raw)
    for name, version, raw in (("human-permissions", "0.0.94", permission),):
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
            if row["catalog_id"] == "chart:aep":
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
        (PROJECT / "uv.lock").read_bytes()
    )
    model_contents["model-policy"] = canonical_json(model_policy)
    for wire in registry["model_wire_contracts"]:
        wire["runtime_digest"] = runner["digest"]
        wire["execution_policy_sha256"] = digest(model_contents["model-policy"])
    mcp_contents = _mcp_review_declarations(profile, registry, manifest) if mcp_review else {}
    if native_review:
        _native_review_declarations(profile, registry)
    reseal(profile, registry, carrier)
    registry_raw = canonical_json(registry)
    blobs = {
        "schema:aep-schema": schema,
        "wheel:aep-python": application_wheel
        if application_wheel is not None
        else b"synthetic unexecuted wheel bytes",
        "registry-v2": registry_raw,
        "human-permissions": permission,
        **model_contents,
        **mcp_contents,
    }
    if application_wheel is not None:
        from ai_support.migration_artifacts import produce_migration_artifact

        migration = copy.deepcopy(
            next(row for row in manifest["artifacts"] if row["artifact_id"] == "schema:aep-schema")
        )
        migration.update(
            artifact_id="schema:application-migrations",
            repository="https://example.invalid/application-migrations",
            version="0.0.53",
            dependencies=["wheel:aep-python"],
        )
        manifest["artifacts"].append(migration)
        backend = next(
            row for row in manifest["artifacts"] if row["artifact_id"] == "image:aep-backend"
        )
        # Select the authority fixture's migration ID once within this family.
        assert backend["dependencies"].count("schema:aep-schema") == 1
        backend["dependencies"] = [
            migration["artifact_id"] if key == "schema:aep-schema" else key
            for key in backend["dependencies"]
        ]
        blobs[migration["artifact_id"]] = produce_migration_artifact(
            application_wheel, "wheel:aep-python"
        )
        for domain in ("knowledge", "memory"):
            catalog_id = "schema:aep-" + domain + "-schema"
            selected = next(row for row in manifest["artifacts"] if row["catalog_id"] == catalog_id)
            selected["dependencies"] = ["wheel:aep-python"]
            if selected["artifact_id"] not in backend["dependencies"]:
                backend["dependencies"].append(selected["artifact_id"])
            blobs[selected["artifact_id"]] = produce_migration_artifact(
                application_wheel, "wheel:aep-python", domain + "_db"
            )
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
        "record_id": "synthetic-product-preview-originals",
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
    source_files = (
        ("application.yaml", canonical_json(profile)),
        ("release.yaml", canonical_json({"release_manifest_digest": digest(raw_manifest)})),
    )
    compiled = compile_configuration_source(
        files=source_files,
        raw_manifest=raw_manifest,
        **expected,
    )
    arguments = {}
    configuration(arguments, strict_json(compiled.payload_bytes))
    assembled = strict_json(compiled.payload_bytes)
    assembled["spec"].update(
        configuration_digest=compiled.payload_sha256, release_manifest_digest=digest(raw_manifest)
    )
    plan = blueprint["plan"]
    plan.update(
        configuration_digest=compiled.payload_sha256, release_manifest_digest=digest(raw_manifest)
    )
    for build in plan["worker_builds"]:
        build.update(
            configuration_digest=compiled.payload_sha256,
            release_manifest_digest=digest(raw_manifest),
        )
    values = {key: value.encode() for key, value in blueprint["values"].items()}
    for release in plan["releases"]:
        if release["chart_id"] != "chart:aep":
            continue
        result = compile_product_values(
            profile=assembled,
            raw_manifest=raw_manifest,
            packaging_catalog_bytes=packaging,
            deployment_catalog_bytes=catalog,
            plan=plan,
            release_instance_id=release["release_instance_id"],
            runtime_inputs=blueprint["runtimes"][release["release_instance_id"]],
            retained_manifest_bytes={},
        )
        values[release["release_instance_id"]] = result.canonical_bytes
        release["values_digest"] = result.sha256
    selection = ProductPreviewSelection(
        "product",
        tuple(sorted(values.items())),
        canonical_json(plan["worker_builds"]),
        b"[]",
        canonical_json(blueprint["owners"]),
    )
    for key in ("configuration_trust_policy",):
        arguments[key] = canonical_json(arguments[key])
    original = InstallationOriginalInputs(
        **arguments,
        raw_registry=registry_raw,
        artifact_bytes_by_id=tuple(sorted(model_contents.items())),
        workload_identity_artifact_bytes_by_id=(),
        raw_permission_catalog=permission,
        raw_tenant_budget_policy=budget_raw,
        raw_global_budget_policy=global_raw,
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
    return SignedProductPreviewFixture(
        original,
        selection,
        assembled,
        len(manifest["artifacts"]),
        len(plan["releases"]),
        source_files,
    )
