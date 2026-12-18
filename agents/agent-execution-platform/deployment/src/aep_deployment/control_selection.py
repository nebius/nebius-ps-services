"""Pure protected-control selection from untrusted declarations.

Only packaged schemas are read. No catalog admission, signature verification,
resource rendering, original custody, target discovery or runtime authority is
provided. In particular, Secret storage below is a fixed delivery requirement,
not evidence that a Helm release actually uses that storage.
"""

import json
from dataclasses import dataclass, field
from hashlib import sha256

import rfc8785
from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators

from aep_deployment.foundation import compile_profile
from aep_deployment.instance_bindings import DATA, _decode

MAX_PROFILE_BYTES = 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_PLAN_BYTES = 16 * 1024 * 1024
_CONTROL = "protected-control"
_IMPORT = "configuration-import"
_CHART = "chart:aep"
_IMAGE = "image:aep-backend"
_STRICT_VALIDATOR = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)


@dataclass(frozen=True, slots=True, repr=False)
class ControlSelection:
    canonical_bytes: bytes
    sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _validate(value, schema, definition):
    _STRICT_VALIDATOR(
        {"$defs": schema["$defs"], "$ref": "#/$defs/" + definition},
        format_checker=FormatChecker(),
    ).validate(value)


def _index(rows, key):
    result = {row[key]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError("duplicate")
    return result


def _clean(value):
    # Decoding has already bounded bytes, nodes and depth. Canonicalization also
    # rejects unsafe integers and invalid Unicode before any result is emitted.
    rfc8785.dumps(value)
    pending = [value]
    while pending:
        item = pending.pop()
        if type(item) is dict:
            pending.extend(item)
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
        elif type(item) is str and any(ord(c) < 32 or ord(c) == 127 for c in item):
            raise ValueError("text")


def _graph(steps, releases, enabled):
    pending = {}
    for key, step in steps.items():
        needs = set(step["needs"])
        if (
            not needs <= steps.keys()
            or not set(step["workload_ids"]) <= enabled
            or step["release_instance_id"] is not None
            and step["release_instance_id"] not in releases
            or any(steps[need]["phase"] > step["phase"] for need in needs)
        ):
            raise ValueError("dependency")
        pending[key] = needs
    while pending:
        ready = {key for key, needs in pending.items() if not needs}
        if not ready:
            raise ValueError("cycle")
        pending = {key: needs - ready for key, needs in pending.items() if key not in ready}


def _operation(profile, release, step, steps):
    spec = profile["spec"]
    if (
        release["profile"] != "lifecycle"
        or release["chart_id"] != _CHART
        or release["owner_id"] != profile["metadata"]["owner"]
        or release["cluster_binding"] != spec["cluster_binding"]
        or release["namespace"] != spec["namespace_bindings"]["control"]
        or release["delivery_owner"] != "helm"
        or release["mode"] != "install"
        or release["ownership_evidence_ref"] is not None
        or step["site_binding_id"] is not None
        or release["site_binding_id"] is not None
        or step["build_id"] is not None
        or any(not step[key] or step[key] != release[key] for key in ("operation_id", "attempt_id"))
        or [
            s["step_id"]
            for s in steps.values()
            if s["release_instance_id"] == release["release_instance_id"]
        ]
        != [step["step_id"]]
    ):
        raise ValueError("operation")


def _artifacts(manifest, release):
    artifacts = _index(manifest["artifacts"], "artifact_id")
    bindings = release["artifact_bindings"]
    if set(bindings) != {_CHART, _IMAGE} or release["source"] != {
        "kind": "release",
        "artifact_id": bindings[_CHART],
    }:
        raise ValueError("artifacts")
    for family, kind in ((_CHART, "chart"), (_IMAGE, "image")):
        candidates = [a for a in artifacts.values() if a["catalog_id"] == family]
        if len(candidates) != 1 or candidates[0]["artifact_id"] != bindings[family]:
            raise ValueError("artifacts")
        artifact = candidates[0]
        if (
            artifact["kind"] != kind
            or artifact["origin"] != "first_party"
            or artifact["transport"] != "oci"
            or artifact["digest_kind"] != "oci_manifest"
            or artifact["platforms"] != (["linux/amd64"] if kind == "image" else [])
        ):
            raise ValueError("artifacts")
    # Selected transitive dependencies must resolve unambiguously without a
    # missing node, cycle or substituted member of an already selected family.
    complete, active, families = set(), set(), dict(bindings)
    for root in bindings.values():
        pending = [(root, False)]
        while pending:
            key, exiting = pending.pop()
            if exiting:
                active.remove(key)
                complete.add(key)
                continue
            if key in complete:
                continue
            if key in active or key not in artifacts:
                raise ValueError("artifact_dependency")
            artifact = artifacts[key]
            family = artifact["catalog_id"]
            if family in families and families[family] != key:
                raise ValueError("artifact_dependency")
            families[family] = key
            active.add(key)
            pending.append((key, True))
            pending.extend((dependency, False) for dependency in artifact["dependencies"])
    return artifacts[bindings[_CHART]], artifacts[bindings[_IMAGE]]


def _compile(profile_bytes, release_manifest_bytes, plan_bytes, step_id):
    if type(step_id) is not str or not 0 < len(step_id) <= 512:
        raise ValueError("step")
    profile = _decode(profile_bytes, MAX_PROFILE_BYTES)
    manifest = _decode(release_manifest_bytes, MAX_MANIFEST_BYTES)
    plan = _decode(plan_bytes, MAX_PLAN_BYTES)
    for value in (profile, manifest, plan):
        _clean(value)
    domain_bytes = (DATA / "domain.schema.json").read_bytes()
    domain = json.loads(domain_bytes)
    plan_schema = json.loads((DATA / "deployment-plan.schema.json").read_bytes())
    _validate(profile, domain, "DeploymentProfile")
    _validate(manifest, domain, "ReleaseManifest")
    _validate(plan, plan_schema, "ProductInstallationPlan")
    compiled = compile_profile(profile)
    spec = profile["spec"]
    manifest_digest = sha256(release_manifest_bytes).hexdigest()
    if (
        plan["schema_version"] != 1
        or type(plan["schema_version"]) is not int
        or manifest["schema_version"] != 2
        or type(manifest["schema_version"]) is not int
        or plan["deployment_id"] != profile["metadata"]["name"]
        or plan["owner_id"] != profile["metadata"]["owner"]
        or plan["cluster_binding"] != spec["cluster_binding"]
        or plan["configuration_digest"] != spec["configuration_digest"]
        or plan["release_manifest_digest"] != manifest_digest
        or spec["release_manifest_digest"] != manifest_digest
        or plan["deployment_catalog_digest"] != manifest["deployment_catalog_digest"]
        or manifest["configuration_schema_digest"] != sha256(domain_bytes).hexdigest()
        or manifest["minimum_supported_data_version"] > manifest["maximum_supported_data_version"]
        or not set(plan["enabled_workload_ids"]) <= set(manifest["selected_workload_ids"])
        or _CONTROL not in plan["enabled_workload_ids"]
    ):
        raise ValueError("binding")
    steps = _index(plan["steps"], "step_id")
    releases = _index(plan["releases"], "release_instance_id")
    _index(plan["worker_builds"], "build_id")
    if len(
        {(r["cluster_binding"], r["namespace"], r["release_name"]) for r in releases.values()}
    ) != len(releases):
        raise ValueError("release_coordinate")
    operations = [
        (r["operation_id"], r["attempt_id"])
        for r in releases.values()
        if r["profile"] == "lifecycle"
    ]
    if len(set(operations)) != len(operations):
        raise ValueError("operation_identity")
    _graph(steps, releases, set(plan["enabled_workload_ids"]))
    step = steps[step_id]
    if (
        step["unit_id"] != _CONTROL
        or step["phase"] != 9
        or step["workload_ids"] != [_CONTROL]
        or [
            s["step_id"]
            for s in steps.values()
            if s["unit_id"] == _CONTROL or _CONTROL in s["workload_ids"]
        ]
        != [step_id]
    ):
        raise ValueError("step")
    imports = [s for s in steps.values() if s["unit_id"] == _IMPORT]
    if len(imports) != 1:
        raise ValueError("import")
    imported = imports[0]
    if (
        imported["phase"] != 7
        or imported["workload_ids"] != ["lifecycle"]
        or not {"candidate-revision-imported", "no-activation"}
        <= set(imported["postcondition_ids"])
        or step["needs"] != [imported["step_id"]]
    ):
        raise ValueError("import")
    release = releases[step["release_instance_id"]]
    _operation(profile, release, step, steps)
    import_release = releases[imported["release_instance_id"]]
    _operation(profile, import_release, imported, steps)
    if release["delivery_needs"] != [
        dict(
            kind="postcondition",
            step_id=imported["step_id"],
            postcondition_id="candidate-revision-imported",
        )
    ]:
        raise ValueError("delivery")
    chart, image = _artifacts(manifest, release)
    if import_release["source"] != release["source"] or any(
        import_release["artifact_bindings"].get(family) != release["artifact_bindings"][family]
        for family in (_CHART, _IMAGE)
    ):
        raise ValueError("import_artifact")
    identity = {
        key: release[key]
        for key in (
            "release_instance_id",
            "release_name",
            "operation_id",
            "attempt_id",
            "owner_id",
            "namespace",
            "cluster_binding",
        )
    }
    identity.update(
        deployment_id=plan["deployment_id"],
        release_id=manifest["release_id"],
        step_id=step_id,
        unit_id=_CONTROL,
        workload_id=_CONTROL,
        phase=9,
        configuration_import_step_id=imported["step_id"],
    )
    service_name = "aep-protected-control-" + sha256(rfc8785.dumps(identity)).hexdigest()[:20]
    result = dict(
        schema_version=1,
        scope="protected-control-selection",
        qualified_for_runtime=False,
        inputs=dict(
            profile_bytes_sha256=sha256(profile_bytes).hexdigest(),
            profile_sha256=compiled["profile_sha256"],
            configuration_digest=spec["configuration_digest"],
            release_manifest_sha256=manifest_digest,
            plan_bytes_sha256=sha256(plan_bytes).hexdigest(),
            packaging_catalog_digest=manifest["packaging_catalog_digest"],
            deployment_catalog_digest=manifest["deployment_catalog_digest"],
            configuration_schema_digest=manifest["configuration_schema_digest"],
        ),
        selection=identity,
        delivery=dict(
            kind="helm",
            storage="Secret",
            profile="lifecycle",
            owner_ref=release["delivery_owner_ref"],
            chart_artifact_id=chart["artifact_id"],
            chart_digest=chart["digest"],
            chart_archive_digest=chart["archive_digest"],
            values_digest=release["values_digest"],
        ),
        image=dict(
            artifact_id=image["artifact_id"],
            catalog_id=_IMAGE,
            platform="linux/amd64",
            reference=image["repository"] + "@sha256:" + image["digest"],
        ),
        command=[
            "/opt/aep/venv/bin/python",
            "-I",
            "-B",
            "-m",
            "ai_support.deployment_control.control_supervisor",
            "serve",
        ],
        listener=dict(host="0.0.0.0", port=8443, mtls_required=True),
        service=dict(
            kind="ClusterIP",
            name=service_name,
            namespace=release["namespace"],
            port=8443,
            target_port=8443,
            public_route=False,
            owner_scope="operation",
        ),
        filesystem=dict(
            root_read_only=True,
            writable=dict(
                path="/run/aep-control", medium="Memory", size_bytes=8 * 1024 * 1024, private=True
            ),
            bootstrap=dict(
                path="/run/aep-bootstrap",
                read_only=True,
                executable=False,
                inventory="closed",
                import_bytes="unchanged-exclusive-owned-regular-leaves",
            ),
            spill_allowed=False,
        ),
        unresolved_obligations=[
            "catalog-and-mirror-admission",
            "signature-and-artifact-authentication",
            "chart-rendering-and-delivery",
            "bootstrap-custody-and-pinned-verifier",
            "actual-helm-secret-custody",
            "genuine-original-and-current-plan-authority",
            "eight-serving-materials-actual-secret-reads",
            "supervisor-and-runtime-qualification",
        ],
    )
    content = rfc8785.dumps(result)
    return ControlSelection(content, sha256(content).hexdigest())


def compile_control_selection(
    *, profile_bytes: bytes, release_manifest_bytes: bytes, plan_bytes: bytes, step_id: str
) -> ControlSelection:
    """Select fixed requirements, never qualify or authenticate supplied bytes.

    Wire digests bind all three inputs exactly. The separate canonical profile
    digest follows the foundation owner; configuration_digest remains the
    profile's declared configuration identity. No equivalence is inferred.
    Limits are 1 MiB profile, 16 MiB manifest and 16 MiB plan, with the shared
    decoder's 100,000-node/64-depth bounds. Errors never include input content.
    """
    try:
        return _compile(profile_bytes, release_manifest_bytes, plan_bytes, step_id)
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        OverflowError,
        ValidationError,
    ):
        raise ValueError("control_selection_invalid") from None
