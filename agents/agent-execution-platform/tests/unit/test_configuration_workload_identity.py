"""Exact declaration closure and work bounds; synthetic inputs grant no authority."""

import copy
import dataclasses
import inspect
import threading
from collections import UserDict

import pytest
from tests.fixtures.workload_identity_declarations import install_identity, sha
from tests.unit.test_configuration_references import arguments, documents, reseal

from ai_support import configuration_artifacts as facade
from ai_support import configuration_workload_identity as owner
from ai_support.configuration_references import _check_configuration_references
from ai_support.contracts import canonical_json, strict_json


@pytest.fixture
def content():
    profile, registry, manifest = documents()
    blobs = install_identity(profile, registry, manifest)
    return profile, registry, manifest, blobs


def check(content, cancel=None):
    profile, registry, manifest, blobs = content
    carrier = next(r for r in manifest["artifacts"] if r["artifact_id"] == "registry-v2")
    reseal(profile, registry, carrier)
    args = arguments(profile, registry, manifest)
    references = _check_configuration_references(**args)
    return owner._check_workload_identity_artifacts(
        **args,
        registry_artifact_id=references.registry_artifact_id,
        artifacts=owner._snapshot_workload_artifacts(blobs),
        cancel_event=cancel or threading.Event(),
    )


def reseal_adapter(content):
    profile, registry, _, blobs = content
    adapter = registry["workload_identity_adapters"][0]
    adapter["digest"] = sha(canonical_json({k: v for k, v in adapter.items() if k != "digest"}))
    reference = {k: adapter[k] for k in ("profile_id", "revision", "digest")}
    profile["spec"]["workload_identity_bindings"][0]["adapter_profile"] = reference
    evidence = strict_json(blobs["workload-qualification"])
    evidence["adapter_profile"] = reference
    set_blob(content, "workload-qualification", evidence)


def set_blob(content, identity, value):
    profile, registry, manifest, blobs = content
    blobs[identity] = canonical_json(value)
    digest = sha(blobs[identity])
    row = next(r for r in manifest["artifacts"] if r["artifact_id"] == identity)
    row["digest"] = digest
    for evidence in row["evidence"]:
        evidence["subject_digest"] = digest
    if identity == "workload-configuration":
        profile["spec"]["workload_identity_bindings"][0]["configuration_digest"] = digest
    elif identity == "workload-schema":
        profile["spec"]["workload_identity_bindings"][0]["configuration_schema_digest"] = digest
        registry["workload_identity_adapters"][0]["configuration_schema_digest"] = digest
        evidence = strict_json(blobs["workload-qualification"])
        evidence["configuration_schema_digest"] = digest
        set_blob(content, "workload-qualification", evidence)
        reseal_adapter(content)


def test_positive_exact_declarations_are_immutable_and_never_runtime_authority(content):
    result = check(content)
    assert len(result.binding_references) == 1
    assert len(result.service_references) == 1
    assert len(result.artifact_references) == 3
    assert not result.qualified_for_runtime
    assert result.qualification_scope == "release-publisher-adapter-contract"
    assert "fixture-cloud-project" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.qualified_for_runtime = True
    assert (
        inspect.signature(facade.verify_configuration_references)
        .parameters["workload_identity_artifact_bytes_by_id"]
        .default
        is inspect.Parameter.empty
    )


@pytest.mark.parametrize(
    "case",
    [
        "unknown_adapter",
        "revision",
        "digest",
        "disabled",
        "revoked",
        "consumer",
        "purpose",
        "environment",
        "service_kind",
        "service_scope",
        "service_capability",
        "evidence_selection",
        "duplicate_adapter",
        "duplicate_consumer",
        "duplicate_route",
        "unused_binding",
        "read_to_provisioning",
    ],
)
def test_identity_and_independent_route_joins_reject(content, case):
    profile, registry, _, _ = content
    binding = profile["spec"]["workload_identity_bindings"][0]
    service = profile["spec"]["services"][-1]
    adapter = registry["workload_identity_adapters"][0]
    consumer = registry["workload_identity_consumers"][0]
    if case in {"unknown_adapter", "revision", "digest"}:
        key = "profile_id" if case == "unknown_adapter" else case
        binding["adapter_profile"][key] = 2 if key == "revision" else "b" * 64
    elif case in {"disabled", "revoked"}:
        adapter["release_status"] = case
        reseal_adapter(content)
    elif case in {"consumer", "purpose", "environment"}:
        binding[
            {"consumer": "consumer_id", "purpose": "purpose", "environment": "environment_id"}[case]
        ] = "foreign"
    elif case.startswith("service_"):
        service[
            {
                "service_kind": "kind",
                "service_scope": "scope_profile_id",
                "service_capability": "capability_profile_id",
            }[case]
        ] = "model" if case == "service_kind" else "foreign"
    elif case == "evidence_selection":
        binding["qualification_evidence_ids"] = ["foreign"]
    elif case == "duplicate_adapter":
        registry["workload_identity_adapters"].append(copy.deepcopy(adapter))
    elif case in {"duplicate_consumer", "duplicate_route"}:
        other = copy.deepcopy(consumer)
        if case == "duplicate_route":
            other["consumer_id"] = "other"
        registry["workload_identity_consumers"].append(other)
    elif case == "unused_binding":
        del service["workload_identity_binding_id"]
        binding["adapter_profile"]["profile_id"] = "unresolved-unused"
    elif case == "read_to_provisioning":
        # All identity-side statements agree. The independent read route still rejects.
        other = {
            **consumer,
            "consumer_id": "fixture-provisioner",
            "purpose": "provision",
            "capability_profile_id": "provision-v1",
        }
        registry["workload_identity_consumers"].append(other)
        for row in (binding, adapter):
            row.update(consumer_id=other["consumer_id"], purpose=other["purpose"])
        reseal_adapter(content)
    with pytest.raises(ValueError, match="configuration_references_workload_identity"):
        check(content)


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "extra",
        "changed_bytes",
        "kind",
        "origin",
        "manifest_digest",
        "configuration_invalid",
        "evidence_consumer",
        "evidence_scope",
        "evidence_profile",
        "evidence_result",
        "cross_role",
        "noncanonical",
        "duplicate_json",
        "nonfinite",
    ],
)
def test_exact_content_and_publisher_statement_joins_reject(content, case):
    profile, registry, manifest, blobs = content
    row = next(r for r in manifest["artifacts"] if r["artifact_id"] == "workload-configuration")
    if case == "missing":
        del blobs["workload-schema"]
    elif case == "extra":
        blobs["extra"] = b"{}"
    elif case in {"changed_bytes", "noncanonical", "duplicate_json", "nonfinite"}:
        raw = {
            "changed_bytes": b"{}",
            "noncanonical": b'{ "project": "fixture-cloud-project" }',
            "duplicate_json": b'{"project":"a","project":"b"}',
            "nonfinite": b'{"project":NaN}',
        }[case]
        blobs["workload-configuration"] = raw
        if case != "changed_bytes":
            row["digest"] = sha(raw)
            profile["spec"]["workload_identity_bindings"][0]["configuration_digest"] = sha(raw)
    elif case in {"kind", "origin", "manifest_digest"}:
        row[{"kind": "kind", "origin": "origin", "manifest_digest": "digest"}[case]] = {
            "kind": "schema",
            "origin": "upstream_vendor",
            "manifest_digest": "b" * 64,
        }[case]
    elif case == "configuration_invalid":
        set_blob(content, "workload-configuration", {"project": 42})
    elif case.startswith("evidence_"):
        evidence = strict_json(blobs["workload-qualification"])
        key = {
            "evidence_consumer": "consumer_id",
            "evidence_scope": "scope",
            "evidence_profile": "adapter_profile",
            "evidence_result": "result",
        }[case]
        if key == "adapter_profile":
            evidence[key]["revision"] += 1
        else:
            evidence[key] = "foreign"
        set_blob(content, "workload-qualification", evidence)
    elif case == "cross_role":
        binding = profile["spec"]["workload_identity_bindings"][0]
        binding.update(
            configuration_artifact_id="workload-schema",
            configuration_digest=binding["configuration_schema_digest"],
        )
    with pytest.raises(ValueError, match="configuration_workload_identity_content"):
        check(content)


@pytest.mark.parametrize(
    "keyword,value",
    [
        ("$ref", "https://example.invalid/schema"),
        ("pattern", ".*"),
        ("format", "uri"),
        ("anyOf", [{}]),
        ("$id", "urn:untrusted"),
        ("unknown", True),
    ],
)
def test_unsupported_schema_semantics_reject_before_validation(content, keyword, value):
    schema = strict_json(content[3]["workload-schema"])
    schema[keyword] = value
    set_blob(content, "workload-schema", schema)
    with pytest.raises(ValueError, match="configuration_workload_identity_content"):
        check(content)


def test_aggregate_evaluation_budget_is_shared_and_cancellation_is_preserved(content):
    choices = [str(i).zfill(256) for i in range(16)]
    schema = {
        "type": "object",
        "properties": {
            "values": {
                "type": "array",
                "items": {"type": "string", "maxLength": 256, "enum": choices},
                "maxItems": 100,
            }
        },
        "required": ["values"],
        "additionalProperties": False,
    }
    set_blob(content, "workload-schema", schema)
    set_blob(content, "workload-configuration", {"values": [choices[-1]] * 100})
    assert len(check(content).binding_references) == 1
    bindings = content[0]["spec"]["workload_identity_bindings"]
    bindings.append({**copy.deepcopy(bindings[0]), "binding_id": "second"})
    assert len(check(content).binding_references) == 2
    bindings.append({**copy.deepcopy(bindings[0]), "binding_id": "third"})
    with pytest.raises(ValueError, match="configuration_workload_identity_content"):
        check(content)
    event = threading.Event()
    event.set()
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        check(content, event)


@pytest.mark.parametrize(
    "value", [UserDict(), {"x": bytearray(b"{}")}, {"x": b""}, {"x": b"x" * (1024**2 + 1)}]
)
def test_concrete_bounded_payload_snapshot(value):
    with pytest.raises(ValueError, match="configuration_workload_identity_bytes"):
        owner._snapshot_workload_artifacts(value)
