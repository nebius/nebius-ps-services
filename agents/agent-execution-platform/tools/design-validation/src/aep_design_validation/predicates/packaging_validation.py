"""Read-only packaging invariants. No cryptographic, network or runtime verification."""

import hashlib
import json
from re import fullmatch
from urllib.parse import urlsplit

from aep_deployment.plan import protected_control_packaging_errors


def catalog_errors(catalog, components, acceptance_ids):
    """Validate closed catalog references and ownership after structural validation."""
    errors = protected_control_packaging_errors(catalog)
    artifacts = {a["id"]: a for a in catalog["artifacts"]}
    profiles = {p["id"] for p in catalog["runtime_profiles"]}
    workloads = {w["id"]: w for w in catalog["workloads"]}
    expected = {c["id"] for c in components}
    owners = {c["key"] for c in components}
    if len(artifacts) != len(catalog["artifacts"]) or len(workloads) != len(catalog["workloads"]):
        errors.append("PKG_DUPLICATE_ID")
    if len(profiles) != len(catalog["runtime_profiles"]):
        errors.append("PKG_DUPLICATE_PROFILE")
    if {c for w in workloads.values() for c in w["component_ids"]} != expected:
        errors.append("PKG_COMPONENT_COVERAGE")
    scopes = [r["scope"] for r in catalog["resource_ownership"]]
    if len(scopes) != len(set(scopes)):
        errors.append("PKG_RESOURCE_OWNER")
    for record in catalog["resource_ownership"]:
        if record["lifecycle_owner"] == "installation-lifecycle":
            if (
                record["chart_id"] is not None
                or record["scope"] != "installation-namespaces-bootstrap-coordination-recovery"
            ):
                errors.append("PKG_RESOURCE_OWNER")
            continue
        if record["lifecycle_owner"] == "project-lifecycle":
            if (
                record["chart_id"] is not None
                or record["scope"] != "project-execution-namespaces-baseline-policy-quotas"
            ):
                errors.append("PKG_RESOURCE_OWNER")
            continue
        if artifacts.get(record["chart_id"], {}).get("kind") != "chart":
            errors.append("PKG_RESOURCE_CHART")
    for workload in workloads.values():
        if workload["owner"] not in owners or not set(workload["acceptance_ids"]) <= acceptance_ids:
            errors.append("PKG_WORKLOAD_OWNER_OR_TEST")
        if not set(workload["artifact_ids"]) <= artifacts.keys():
            errors.append("PKG_ARTIFACT_REFERENCE")
        chart = workload["chart_id"]
        if chart and (
            chart not in workload["artifact_ids"] or artifacts.get(chart, {}).get("kind") != "chart"
        ):
            errors.append("PKG_CHART_REFERENCE")
        profile = workload["runtime_profile"]
        runtime = workload["kind"] not in {"Resources", "Content", "External"}
        if (runtime and profile not in profiles) or (not runtime and profile is not None):
            errors.append("PKG_RUNTIME_PROFILE")
        if workload["kind"] == "Pod" and chart is not None:
            errors.append("PKG_TASK_HELM_OWNER")
    knowledge_reader = workloads.get("knowledge-read-mcp", {})
    if (
        knowledge_reader.get("component_ids") != ["C-17"]
        or knowledge_reader.get("owner") != "knowledge"
        or knowledge_reader.get("kind") != "Deployment"
        or knowledge_reader.get("condition") != "baseline"
        or knowledge_reader.get("chart_id") != "chart:aep"
        or knowledge_reader.get("runtime_profile") != "service"
        or knowledge_reader.get("entrypoint") != "knowledge-mcp --profile retrieval"
        or knowledge_reader.get("artifact_ids") != ["image:aep-backend", "chart:aep"]
    ):
        errors.append("PKG_KNOWLEDGE_READER_BOUNDARY")
    coordinator, workspace = workloads.get("runner", {}), workloads.get("sandbox", {})
    if (
        coordinator.get("kind") != "Pod"
        or coordinator.get("node_pool") != "core-services"
        or coordinator.get("chart_id") is not None
        or coordinator.get("owner") != "controller"
        or coordinator.get("max_runs_per_pod") != 1
        or coordinator.get("restart_policy") != "Never"
        or coordinator.get("runtime_profile") != "runner"
        or coordinator.get("component_ids") != ["C-21"]
        or coordinator.get("artifact_ids") != ["image:aep-agent-runner"]
    ):
        errors.append("PKG_COORDINATOR_BOUNDARY")
    if (
        workspace.get("kind") != "Pod"
        or workspace.get("node_pool") != "task-runners"
        or workspace.get("owner") != "controller"
        or workspace.get("chart_id") is not None
        or workspace.get("runtime_profile") != "sandbox"
        or workspace.get("component_ids") != ["C-33"]
        or workspace.get("artifact_ids") != ["image:aep-task-sandbox"]
    ):
        errors.append("PKG_WORKSPACE_BOUNDARY")
    return sorted(set(errors))


def compatibility_subject(manifest):
    """Return the acyclic, location-independent release evidence subject."""
    subject = {
        key: manifest[key]
        for key in [
            "configuration_schema_digest",
            "packaging_catalog_digest",
            "deployment_catalog_digest",
            "minimum_supported_data_version",
            "maximum_supported_data_version",
            "platforms",
        ]
    }
    subject["upgrade_edges"] = [
        {key: value for key, value in edge.items() if key != "qualification_ref"}
        for edge in manifest["upgrade_edges"]
    ]
    subject["selected_workload_ids"] = sorted(manifest["selected_workload_ids"])
    subject["artifacts"] = [
        {key: value for key, value in artifact.items() if key not in {"repository", "evidence"}}
        for artifact in sorted(manifest["artifacts"], key=lambda value: value["artifact_id"])
    ]
    return subject


def compatibility_bytes(value):
    """Encode bounded synthetic subject/record JSON; this does not verify signatures."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def compatibility_errors(manifest, record, observations, gates, catalog_digests):
    """Check supplied record contents and observations, not public/provider qualification."""
    errors = set()
    reference = manifest["compatibility_record"]
    if not observations["compatibility_record_available"]:
        errors.add("PKG_COMPATIBILITY_UNAVAILABLE")
    if reference["record_id"] != record["record_id"]:
        errors.add("PKG_COMPATIBILITY_ID")
    if reference["digest"] != hashlib.sha256(compatibility_bytes(record)).hexdigest():
        errors.add("PKG_COMPATIBILITY_DIGEST")
    expected_subject = compatibility_subject(manifest)
    if (
        record["subject"] != expected_subject
        or reference["subject_digest"]
        != hashlib.sha256(compatibility_bytes(expected_subject)).hexdigest()
    ):
        errors.add("PKG_COMPATIBILITY_SUBJECT")
    if any(record[key] != value for key, value in catalog_digests.items()):
        errors.add("PKG_COMPATIBILITY_CATALOG")
    checks = record["checks"]
    if len({check["gate_id"] for check in checks}) != len(checks):
        errors.add("PKG_COMPATIBILITY_DUPLICATE_GATE")
    if {check["gate_id"] for check in checks} != set(gates):
        errors.add("PKG_COMPATIBILITY_GATE_COVERAGE")
    for check in checks:
        gate = gates.get(check["gate_id"])
        if gate and set(check["acceptance_ids"]) != set(gate["acceptance_ids"]):
            errors.add("PKG_COMPATIBILITY_ACCEPTANCE_COVERAGE")
        if any(
            evidence["subject_digest"] != reference["subject_digest"]
            for evidence in check["evidence_refs"]
        ):
            errors.add("PKG_COMPATIBILITY_EVIDENCE_SUBJECT")
    evidence_urls = {evidence["url"] for check in checks for evidence in check["evidence_refs"]}
    if any(edge["qualification_ref"] not in evidence_urls for edge in manifest["upgrade_edges"]):
        errors.add("PKG_UPGRADE_EVIDENCE_UNRESOLVED")
    if not observations["compatibility_evidence_verified"]:
        errors.add("PKG_COMPATIBILITY_EVIDENCE_UNVERIFIED")
    return sorted(errors)


def release_errors(manifest, catalog):
    """Check inventory closure, identity and evidence metadata, not evidence bytes."""
    errors = []
    artifacts = {a["artifact_id"]: a for a in manifest["artifacts"]}
    families = {a["id"]: a for a in catalog["artifacts"]}
    workloads = {w["id"]: w for w in catalog["workloads"]}
    selected = set(manifest["selected_workload_ids"])
    if len(artifacts) != len(manifest["artifacts"]):
        errors.append("PKG_DUPLICATE_ARTIFACT")
    if not selected <= workloads.keys():
        errors.append("PKG_UNKNOWN_WORKLOAD")
    if not {w["id"] for w in workloads.values() if w["condition"] == "baseline"} <= selected:
        errors.append("PKG_BASELINE_INCOMPLETE")
    if "cnpg-field-gap" in selected and {"app-db", "app-pooler", "temporal-db"} & selected:
        errors.append("PKG_CNPG_OWNER_CONFLICT")
    needed = {a for w in workloads.values() if w["id"] in selected for a in w["artifact_ids"]}
    included = {a["catalog_id"] for a in artifacts.values()}
    if not needed <= included:
        errors.append("PKG_RELEASE_INCOMPLETE")
    if manifest["minimum_supported_data_version"] > manifest["maximum_supported_data_version"]:
        errors.append("PKG_DATA_VERSION_RANGE")
    coordinates = set()
    for artifact in artifacts.values():
        family = families.get(artifact["catalog_id"])
        if family is None or (family["kind"], family["origin"]) != (
            artifact["kind"],
            artifact["origin"],
        ):
            errors.append("PKG_FAMILY_MISMATCH")
        if artifact["version"].lower() in {"latest", "main", "master", "head"}:
            errors.append("PKG_MOVING_VERSION")
        if (
            family
            and artifact["origin"] in {"first_party", "upstream_assembly"}
            and artifact["name"] != family["name"]
        ):
            errors.append("PKG_FAMILY_NAME")
        coordinate = (artifact["kind"], artifact["repository"], artifact["version"])
        if coordinate in coordinates:
            errors.append("PKG_VERSION_CONFLICT")
        coordinates.add(coordinate)
        if not set(artifact["dependencies"]) <= artifacts.keys():
            errors.append("PKG_DEPENDENCY_MISSING")
        if artifact["artifact_id"] in artifact["dependencies"]:
            errors.append("PKG_DEPENDENCY_CYCLE")
        evidence = artifact["evidence"]
        if any(e["subject_digest"] != artifact["digest"] for e in evidence):
            errors.append("PKG_EVIDENCE_SUBJECT")
        kinds = {e["kind"] for e in evidence if e["issuer"] == "release"}
        required = {"license", "qualification"}
        if artifact["origin"] in {"first_party", "upstream_assembly"}:
            required |= {"signature", "sbom", "provenance", "vulnerability"}
        if not required <= kinds:
            errors.append("PKG_EVIDENCE_MISSING")
        if any(e["kind"] == "upstream_signature" and e["issuer"] != "upstream" for e in evidence):
            errors.append("PKG_EVIDENCE_ISSUER")
        if not any(
            e["kind"] == "license" and e["digest"] == artifact["license_manifest_digest"]
            for e in evidence
        ):
            errors.append("PKG_LICENSE_DIGEST")
        if artifact["kind"] == "chart":
            if (
                artifact["transport"] == "oci"
                and artifact["repository"].rsplit("/", 1)[-1] != artifact["name"]
            ):
                errors.append("PKG_HELM_NAME")
            if (
                artifact["transport"] == "https"
                and artifact["archive_digest"] != artifact["digest"]
            ):
                errors.append("PKG_ARCHIVE_DIGEST")
    # Iterative traversal bounds recursion even for adversarially deep inventories.
    pending = {key: set(a["dependencies"]) & artifacts.keys() for key, a in artifacts.items()}
    while pending:
        ready = {key for key, deps in pending.items() if not deps}
        if not ready:
            errors.append("PKG_DEPENDENCY_CYCLE")
            break
        pending = {key: deps - ready for key, deps in pending.items() if key not in ready}
    return sorted(set(errors))


def publication_errors(profile):
    """Resolve protected publisher handles; no credentials are fetched."""
    errors = []
    bindings = {b["id"]: b for b in profile["credential_bindings"]}
    if len(bindings) != len(profile["credential_bindings"]):
        errors.append("PKG_CREDENTIAL_DUPLICATE")
    for field, purpose in [
        ("image_push_credential_id", "registry_push"),
        ("chart_push_credential_id", "registry_push"),
        ("evidence_publish_credential_id", "evidence_publish"),
        ("signing_key_id", "signing_key"),
    ]:
        if bindings.get(profile[field], {}).get("purpose") != purpose:
            errors.append("PKG_CREDENTIAL_UNRESOLVED")
    key = bindings.get(profile["signing_key_id"], {}).get("protected_handle")
    if key and any(
        b["purpose"] != "signing_key" and b["protected_handle"] == key for b in bindings.values()
    ):
        errors.append("PKG_SIGNING_KEY_REUSE")
    return sorted(set(errors))


def access_errors(access, manifest, namespace_bindings):
    """Resolve per-artifact mirrors and pull SecretRefs against signed identities."""
    errors = []
    artifacts = {a["artifact_id"]: a for a in manifest["artifacts"]}
    credentials = {c["id"]: c["secret_ref"] for c in access["pull_credentials"]}
    if len(credentials) != len(access["pull_credentials"]):
        errors.append("PKG_PULL_CREDENTIAL_DUPLICATE")
    seen = set()
    for mirror in access["mirrors"]:
        aid = mirror["artifact_id"]
        if aid in seen:
            errors.append("PKG_DUPLICATE_MIRROR")
        seen.add(aid)
        artifact = artifacts.get(aid)
        if artifact is None:
            errors.append("PKG_MIRROR_UNKNOWN")
            continue
        location = mirror["repository"]
        if artifact["transport"] == "oci":
            valid = fullmatch(
                r"[a-z0-9]+(?:[.-][a-z0-9]+)*(?::[0-9]+)?/"
                r"[a-z0-9]+(?:[._-][a-z0-9]+)*"
                r"(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)*",
                location,
            )
        else:
            parsed = urlsplit(location)
            valid = (
                parsed.scheme == "https"
                and parsed.hostname
                and not parsed.username
                and not parsed.password
                and not parsed.query
                and not parsed.fragment
            )
        if not valid:
            errors.append("PKG_MIRROR_LOCATION")
        if (
            artifact["kind"] == "chart"
            and artifact["transport"] == "oci"
            and location.rsplit("/", 1)[-1] != artifact["name"]
        ):
            errors.append("PKG_MIRROR_CHART_NAME")
        credential_id = mirror.get("pull_credential_id")
        if credential_id:
            secret = credentials.get(credential_id)
            if (
                secret is None
                or secret["namespace_ref"] not in namespace_bindings
                or secret["consumer_id"] != "artifact-puller"
            ):
                errors.append("PKG_PULL_CREDENTIAL_UNRESOLVED")
    return sorted(set(errors))


def verification_errors(manifest, signature, trust, observations):
    """Compare synthetic verification receipts, never substitute for crypto verification.

    The future publisher obtains these facts from independent clean-client tests;
    fixture booleans and hashes in this design workspace are not such evidence.
    """
    errors = []
    keys = [k["signer_identity"] for k in trust["trusted_keys"]]
    if len(keys) != len(set(keys)):
        errors.append("PKG_DUPLICATE_TRUST_KEY")
    if (
        signature["signer_identity"] != manifest["signer_identity"]
        or signature["signer_identity"] not in keys
    ):
        errors.append("PKG_UNTRUSTED_SIGNER")
    if signature["bundle_digest"] != observations["signature_bundle_digest"]:
        errors.append("PKG_SIGNATURE_BUNDLE_TAMPERED")
    if signature["manifest_digest"] != observations["manifest_digest"]:
        errors.append("PKG_MANIFEST_TAMPERED")
    trusted_key = next(
        (k for k in trust["trusted_keys"] if k["signer_identity"] == signature["signer_identity"]),
        None,
    )
    if (
        not trusted_key
        or observations["verified_public_key_digest"] != trusted_key["public_key_digest"]
    ):
        errors.append("PKG_UNTRUSTED_FINGERPRINT")
    actual = {a["artifact_id"]: a for a in observations["artifacts"]}
    if len(actual) != len(observations["artifacts"]):
        errors.append("PKG_DUPLICATE_OBSERVATION")
    if set(actual) != {a["artifact_id"] for a in manifest["artifacts"]}:
        errors.append("PKG_PUBLICATION_INCOMPLETE")
    for artifact in manifest["artifacts"]:
        observed = actual.get(artifact["artifact_id"])
        if not observed:
            continue
        if observed["digest"] != artifact["digest"]:
            errors.append("PKG_ARTIFACT_TAMPERED")
        first_party = artifact["origin"] in {"first_party", "upstream_assembly"}
        if first_party and not observed["anonymous_download"]:
            errors.append("PKG_ANONYMOUS_DOWNLOAD")
        if not observed["evidence_verified"]:
            errors.append("PKG_EVIDENCE_UNVERIFIED")
    if not observations["signature_verified"]:
        errors.append("PKG_SIGNATURE_UNVERIFIED")
    if not observations["anonymous_publish_denied"]:
        errors.append("PKG_ANONYMOUS_PUBLISH")
    if not observations["public_evidence_download"]:
        errors.append("PKG_PUBLIC_EVIDENCE")
    return sorted(set(errors))


def validate_packaging(contracts, domain, components, acceptance_ids, check):
    """Run bundled schema and focused mutation fixtures via the native validator."""
    import copy

    from jsonschema import FormatChecker

    from ..schemas import validator as Draft202012Validator

    catalog = json.loads((contracts / "packaging.json").read_text())
    catalog_schema = Draft202012Validator(
        json.loads((contracts / "schemas/packaging.schema.json").read_text())
    )
    catalog_schema.validate(catalog)
    check(not catalog_errors(catalog, components, acceptance_ids), "Packaging catalog references")
    for component in components:
        check(
            component.get("packaging_contract")
            == {"catalog": "packaging.json", "component_id": component["id"]},
            f"Component packaging owner {component['id']}",
        )
    fixtures = json.loads((contracts / "fixtures/packaging.json").read_text())
    names = [case["name"] for case in fixtures["cases"]]
    check(len(names) == len(set(names)), "Duplicate packaging fixture name")
    definitions = {
        "manifest": "ReleaseManifest",
        "publication": "PublicationProfile",
        "compatibility_record": "ReleaseCompatibilityRecord",
        "access": "ArtifactAccess",
        "signature": "ReleaseSignature",
        "trust": "ReleaseTrustPolicy",
    }
    check(
        fixtures["base"]["manifest"]["packaging_catalog_digest"]
        == hashlib.sha256((contracts / "packaging.json").read_bytes()).hexdigest(),
        "Synthetic packaging catalog digest is stale",
    )
    compatibility = json.loads((contracts / "compatibility.json").read_text())
    gates = {gate["id"]: gate for gate in compatibility["gates"]}
    catalog_digests = {
        key: hashlib.sha256((contracts / filename).read_bytes()).hexdigest()
        for key, filename in [
            ("acceptance_catalog_digest", "acceptance.json"),
            ("compatibility_catalog_digest", "compatibility.json"),
        ]
    }
    for case in fixtures["cases"]:
        context = copy.deepcopy(fixtures["base"])
        context["catalog"] = copy.deepcopy(catalog)
        for patch in case["patches"]:
            parent = context
            for part in patch["path"][:-1]:
                parent = parent[part]
            key = patch["path"][-1]
            if patch["op"] == "remove":
                del parent[key]
            elif patch["op"] == "add" and isinstance(parent, list):
                parent.insert(key, copy.deepcopy(patch["value"]))
            elif patch["op"] in {"add", "replace"}:
                parent[key] = copy.deepcopy(patch["value"])
            else:
                raise ValueError("Unknown packaging fixture operation")
        shape_errors = list(catalog_schema.iter_errors(context["catalog"]))
        for key, definition in definitions.items():
            schema = {"$defs": domain["$defs"], "$ref": "#/$defs/" + definition}
            shape_errors.extend(
                Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(
                    context[key]
                )
            )
        check(
            (not shape_errors) == case["expected_shape_valid"],
            f"Packaging shape {case['name']}: {[str(e.message) for e in shape_errors]}",
        )
        if shape_errors:
            continue
        # Rebind unchanged historical catalog inputs to this snapshot. Preserve
        # intentional mutations, missing/duplicate gates and mismatching digests.
        record = context["compatibility_record"]
        reference = context["manifest"]["compatibility_record"]
        digest_was_valid = (
            reference["digest"] == hashlib.sha256(compatibility_bytes(record)).hexdigest()
        )
        original = fixtures["base"]["compatibility_record"]
        for key, value in catalog_digests.items():
            if record[key] == original[key]:
                record[key] = value
        original_checks = {row["gate_id"]: row for row in original["checks"]}
        for row in record["checks"]:
            gate = gates.get(row["gate_id"])
            old = original_checks.get(row["gate_id"])
            if gate and old and row["acceptance_ids"] == old["acceptance_ids"]:
                row["acceptance_ids"] = gate["acceptance_ids"][:]
        if set(original_checks) <= {row["gate_id"] for row in record["checks"]}:
            for gate in gates.values():
                if gate["id"] not in original_checks:
                    record["checks"].append(
                        dict(
                            gate_id=gate["id"],
                            acceptance_ids=gate["acceptance_ids"][:],
                            result="deployment_required",
                            applicability_basis="Synthetic definition only; no runtime qualification.",
                            evidence_refs=[],
                        )
                    )
        if digest_was_valid:
            reference["digest"] = hashlib.sha256(compatibility_bytes(record)).hexdigest()
        lane = case["lane"]
        if lane == "catalog":
            issues = catalog_errors(context["catalog"], components, acceptance_ids)
        elif lane == "release":
            # Small synthetic release scope, not a purported full production release.
            subset = copy.deepcopy(context["catalog"])
            subset["workloads"] = [
                w
                for w in subset["workloads"]
                if w["id"] in fixtures["release_catalog_workload_ids"]
            ]
            issues = release_errors(context["manifest"], subset)
        elif lane == "publication":
            issues = publication_errors(context["publication"])
        elif lane == "access":
            issues = access_errors(context["access"], context["manifest"], {"control"})
        elif lane == "verification":
            issues = verification_errors(
                context["manifest"], context["signature"], context["trust"], context["observations"]
            )
            issues = sorted(
                set(
                    issues
                    + compatibility_errors(
                        context["manifest"],
                        context["compatibility_record"],
                        context["observations"],
                        gates,
                        catalog_digests,
                    )
                )
            )
        elif lane == "compatibility":
            issues = compatibility_errors(
                context["manifest"],
                context["compatibility_record"],
                context["observations"],
                gates,
                catalog_digests,
            )
        else:
            raise ValueError("Unknown packaging fixture lane")
        check(
            issues == sorted(case["expected_codes"]),
            f"Packaging semantics {case['name']}: {issues}",
        )
