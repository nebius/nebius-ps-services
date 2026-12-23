"""Use the real deployment renderer. Model owner pins only, without a cluster."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from aep_deployment.runtime_templates import compile_runtime_content
from tests.unit.test_project_execution import placement_case, rewrite
from tests.unit.test_project_execution import records as records

from ai_support.contracts import canonical_json
from ai_support.coordinator_content import assess_coordinator
from ai_support.task_context.inputs import sha
from ai_support.task_context.records import WorkingStateError


@pytest.fixture(
    scope="module", params=["registry.example.invalid", "registry.example.invalid:5443"]
)
def release(request):
    rows = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_bytes()
    )["fixtures"]
    manifest = next(row["value"] for row in rows if row["name"] == "ReleaseManifest-valid")
    image = next(row for row in manifest["artifacts"] if row["kind"] == "image")
    image.update(
        name="aep-agent-runner",
        artifact_id="image:aep-agent-runner",
        catalog_id="image:aep-agent-runner",
        repository=request.param + "/product/aep-agent-runner",
        digest="1" * 64,
    )
    return json.dumps(manifest | {"artifacts": [image]}, indent=1).encode()


@pytest.fixture(scope="module")
def rendered(records, release):
    case = placement_case(records)
    baseline = replace(case["pins"].baseline, service_account="dedicated-c21")
    case.update(
        pins=replace(case["pins"], baseline=baseline),
        observed=replace(case["observed"], baseline=baseline),
    )
    spec = json.loads(case["profile"])["spec"]
    rewrite(case, "profile", spec=spec | {"release_manifest_digest": sha(release)})
    rewrite(case, "launch", runtime_digest="1" * 64)
    compiled = compile_runtime_content(
        profile_bytes=case["profile"],
        release_manifest_bytes=release,
        resource_profile_id=case["resources"].profile_id,
    )
    return dict(
        **case, manifest=release, content=compiled.canonical_bytes, content_sha256=compiled.sha256
    )


@pytest.fixture
def candidate(rendered):
    # Share the immutable originals, while keeping each test's replacements local.
    return dict(rendered)


def test_real_renderer_review_returns_coordinates_bound_to_content_only(candidate):
    result = assess_coordinator(**candidate)
    assert result.content_sha256 == sha(candidate["content"])
    assert result.placement.namespace_uid == "ns-uid"
    assert result.placement.service_account == "dedicated-c21"
    assert result.placement.launch_sha256 == sha(candidate["launch"])
    assert result.qualified_for_runtime is False
    assert result.placement.service_account not in repr(result)
    assert result.content_sha256 not in repr(result) and not hasattr(result, "pod_template")


def refused(candidate):
    with pytest.raises(WorkingStateError) as error:
        assess_coordinator(**candidate)
    assert "sensitive" not in str(error.value)


@pytest.mark.parametrize(
    "change",
    [
        {"repository": "implicit/product/runner"},
        {"repository": "registry.example.invalid:0/product/runner"},
        {"repository": "registry.example.invalid:65536/product/runner"},
        {"repository": "registry.example.invalid:000443/product/runner"},
        {"repository": "registry.example.invalid/product/runner\n"},
        {"platforms": ["linux/arm64"]},
        {"catalog_id": "image:other"},
        {"origin": "third_party"},
        {"artifact_id": "ambiguous"},
    ],
)
def test_matching_input_pins_do_not_bypass_runner_selection(candidate, change):
    manifest = json.loads(candidate["manifest"])
    image = manifest["artifacts"][0]
    if "artifact_id" in change:
        manifest["artifacts"].append(image | change)
    else:
        image.update(change)
    candidate["manifest"] = canonical_json(manifest)
    spec = json.loads(candidate["profile"])["spec"]
    spec["release_manifest_digest"] = sha(candidate["manifest"])
    rewrite(candidate, "profile", spec=spec)
    value = json.loads(candidate["content"])
    value["inputs"].update(
        profile_sha256=sha(candidate["profile"]),
        release_manifest_sha256=sha(candidate["manifest"]),
    )
    value["pod_template"]["spec"]["containers"][0]["image"] = (
        image["repository"] + "@sha256:" + image["digest"]
    )
    reseal(candidate, value)
    refused(candidate)


def reseal(candidate, document):
    # Even a replaced digest must not make a forbidden shape admissible.
    document["template_sha256"] = sha(canonical_json(document["pod_template"]))
    candidate["content"] = canonical_json(document)
    candidate["content_sha256"] = sha(candidate["content"])


@pytest.mark.parametrize(
    "part,patch",
    [
        ("metadata", {"namespace": "foreign"}),
        ("metadata", {"annotations": {"inject": "sensitive"}}),
        ("spec", {"automountServiceAccountToken": True}),
        ("spec", {"automountServiceAccountToken": 0}),
        ("spec", {"serviceAccountName": "sensitive"}),
        ("spec", {"serviceAccount": "default"}),
        ("spec", {"hostNetwork": True}),
        ("spec", {"hostPID": True}),
        ("spec", {"hostIPC": True}),
        ("spec", {"runtimeClassName": "other"}),
        ("spec", {"nodeSelector": {}}),
        ("spec", {"initContainers": [{"name": "extra"}]}),
        ("spec", {"ephemeralContainers": []}),
        ("spec", {"imagePullSecrets": [{"name": "sensitive"}]}),
        ("spec", {"volumes": [{"name": "tmp", "projected": {"sources": []}}]}),
        ("spec", {"volumes": [{"name": "tmp", "secret": {"secretName": "sensitive"}}]}),
        (
            "spec",
            {"securityContext": {"runAsNonRoot": 1, "seccompProfile": {"type": "RuntimeDefault"}}},
        ),
        ("container", {"image": "registry.example.invalid/other@sha256:" + "1" * 64}),
        ("container", {"volumeMounts": []}),
        ("container", {"envFrom": [{"secretRef": {"name": "sensitive"}}]}),
        ("container", {"env": [{"name": "sensitive", "value": "sensitive"}]}),
        ("container", {"ports": []}),
        ("container", {"lifecycle": {}}),
        ("container", {"command": []}),
        ("container", {"args": []}),
        ("container", {"resources": {}}),
        ("security", {"privileged": 0}),
        ("security", {"allowPrivilegeEscalation": True}),
        ("security", {"capabilities": {"add": ["ALL"]}}),
        ("security", {"readOnlyRootFilesystem": False}),
        ("inputs", {"resource_profile_sha256": "0" * 64}),
        ("inputs", {"resource_policy_sha256": "0" * 64}),
        ("inputs", {"profile_sha256": "0" * 64}),
        ("inputs", {"resource_profile_id": "foreign"}),
        ("inputs", {"artifact_id": "foreign"}),
        ("inputs", {"image_digest": "0" * 64}),
        ("inputs", {"release_manifest_sha256": "0" * 64}),
        ("outer", {"qualified_for_runtime": True}),
        ("outer", {"qualified_for_runtime": 0}),
        ("outer", {"format": "other"}),
        ("outer", {"unresolved_obligations": []}),
        ("outer", {"extra": "sensitive"}),
    ],
)
def test_resealed_content_cannot_confer_additional_authority(candidate, part, patch):
    value = json.loads(candidate["content"])
    template = value["pod_template"]
    spec = template["spec"]
    container = spec["containers"][0]
    target = {
        "outer": value,
        "inputs": value["inputs"],
        "spec": spec,
        "container": container,
        "security": container["securityContext"],
        "metadata": template["metadata"],
    }[part]
    target.update(patch)
    reseal(candidate, value)
    refused(candidate)


@pytest.mark.parametrize("count", [0, 2])
def test_only_the_single_coordinator_is_admitted(candidate, count):
    document = json.loads(candidate["content"])
    document["pod_template"]["spec"]["containers"] *= count
    reseal(candidate, document)
    refused(candidate)


@pytest.mark.parametrize(
    "change",
    ["changed_manifest", "reformatted", "pin", "computed_hash", "launch", "deleting", "incomplete"],
)
def test_originals_remain_required_at_review(candidate, change):
    if change == "changed_manifest":
        candidate["manifest"] += b" "
    if change == "reformatted":
        candidate["content"] += b" "
        candidate["content_sha256"] = sha(candidate["content"])
    if change == "pin":
        candidate["content_sha256"] = "2" * 64
    if change == "computed_hash":
        value = json.loads(candidate["content"])
        candidate["content"] = canonical_json(value | {"template_sha256": "2" * 64})
        candidate["content_sha256"] = sha(candidate["content"])
    if change == "launch":
        rewrite(candidate, "launch", runtime_digest="0" * 64)
    if change == "deleting":
        candidate["observed"] = replace(candidate["observed"], deleting=True)
    if change == "incomplete":
        candidate["content"] = b"{}"
        candidate["content_sha256"] = sha(b"{}")
    refused(candidate)
