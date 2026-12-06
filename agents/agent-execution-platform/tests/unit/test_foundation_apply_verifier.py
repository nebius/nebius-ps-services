"""Consumer composition with modeled upstream proofs and the real full-plan owner.

These tests do not authenticate release signatures or qualify artifact contents.
The upstream adapters are explicit unit doubles; plan predicates, values, schema,
archive membership, input forwarding and rejection ordering execute real code.
"""

import copy
import dataclasses
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from aep_deployment.foundation_chart import compile_foundation_values
from jsonschema import ValidationError
from tests.fixtures.foundation_apply import archive, documents

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import foundation_inputs as owner

PROJECT = Path(__file__).resolve().parents[2]


@pytest.fixture
def consumer(tmp_path, monkeypatch):
    # Only the existing synthetic fixture producer is imported from the tool;
    # production resolves the accepted aep_deployment.plan owner normally.
    monkeypatch.syspath_prepend(str(PROJECT / "tools/design-validation/src"))
    from aep_design_validation.predicates.deployment_fixture_support import synthetic_context

    packaging_raw = (PROJECT / "docs/contracts/packaging.json").read_bytes()
    catalog_raw = (PROJECT / "docs/contracts/deployment.json").read_bytes()
    profile = next(
        row["value"]
        for row in json.loads((PROJECT / "docs/contracts/fixtures/domain.json").read_bytes())[
            "fixtures"
        ]
        if row["name"] == "DeploymentProfile-valid"
    )
    base = strict_json(
        (PROJECT / "deployment/tests/fixtures/slice008/crypto/original-manifest.json").read_bytes()
    )
    # The synthetic producer's seed is the existing complete chart record.
    base["artifacts"].sort(key=lambda row: row["kind"] != "chart")
    context = synthetic_context(
        strict_json(packaging_raw),
        strict_json(catalog_raw),
        base,
        "external",
        owner._digest(catalog_raw),
        profile=profile,
    )
    profile["metadata"].update(name="synthetic", owner="synthetic-owner")
    profile["spec"].update(
        cluster_binding="synthetic-cluster",
        **{
            key: context["selection"][key]
            for key in ("installation", "namespace_bindings", "services", "integration_profiles")
        },
    )
    fixture = documents(tmp_path)
    chart = archive(fixture.members)
    chart_digest = owner._digest(chart)
    (tmp_path / chart_digest).write_bytes(chart)
    manifest = next(iter(context["manifests"].values()))
    next(row for row in manifest["artifacts"] if row["catalog_id"] == "chart:aep-foundation")[
        "archive_digest"
    ] = chart_digest
    raw_manifest = canonical_json(manifest)
    manifest_digest = owner._digest(raw_manifest)
    plan = context["plan"]
    plan["release_manifest_digest"] = manifest_digest
    profile["spec"]["release_manifest_digest"] = manifest_digest
    profile["spec"]["configuration_digest"] = plan["configuration_digest"]
    for instance in plan["instances"]:
        instance["release_manifest_digest"] = manifest_digest
    instance = next(row for row in plan["instances"] if row["unit_id"] == "foundation")
    instance["values_digest"] = compile_foundation_values(
        profile=profile, deployment_id=plan["deployment_id"], instance=instance
    ).sha256
    schema = (owner.DEPLOYMENT_DATA / "domain.schema.json").read_bytes()
    original = dataclasses.replace(
        fixture.original,
        raw_manifest=raw_manifest,
        raw_plan=canonical_json(plan),
        packaging_catalog_bytes=packaging_raw,
        deployment_catalog_bytes=catalog_raw,
        payload_paths=((chart_digest, chart_digest),),
        expected_environment_id="test-environment",
    )
    target = dict(
        deployment_id="synthetic",
        environment_id="test-environment",
        owner_id="synthetic-owner",
        cluster_binding="synthetic-cluster",
        control_namespace="control",
    )
    calls = []
    assembly = SimpleNamespace(
        profile_bytes=canonical_json(profile),
        configuration=SimpleNamespace(payload_sha256=plan["configuration_digest"]),
        release=SimpleNamespace(manifest=SimpleNamespace(manifest_bytes=raw_manifest)),
    )
    bound = SimpleNamespace(manifest=SimpleNamespace(manifest_sha256=manifest_digest))

    def references(**arguments):
        calls.append(("references", arguments))
        return SimpleNamespace(assembly=assembly), ({}, {}, schema)

    def compatibility(**arguments):
        calls.append(("compatibility", arguments))
        return SimpleNamespace(evidence=SimpleNamespace(artifacts=SimpleNamespace(inventory=bound)))

    def archives(**arguments):
        calls.append(("archives", arguments))
        return SimpleNamespace(artifacts=SimpleNamespace(inventory=bound))

    monkeypatch.setattr(
        owner.configuration_artifacts, "_verify_configuration_references", references
    )
    monkeypatch.setattr(owner, "verify_release_compatibility", compatibility)
    monkeypatch.setattr(owner, "verify_release_archives", archives)
    return SimpleNamespace(
        original=original,
        target=target,
        calls=calls,
        plan=plan,
        profile=profile,
        schema=schema,
        assembly=assembly,
    )


def test_original_closure_reaches_each_owner_and_real_complete_plan(consumer):
    event = threading.Event()
    value = owner._verify(
        consumer.original, consumer.target, Path("/unit-only-unused-cosign"), cancel_event=event
    )
    assert value.plan == consumer.original.raw_plan
    assert len(strict_json(value.plan)["instances"]) > 1
    assert [name for name, _ in consumer.calls] == ["references", "compatibility", "archives"]
    references, compatibility, archives = [arguments for _, arguments in consumer.calls]
    assert all(arguments["cancel_event"] is event for _, arguments in consumer.calls)
    for field in (
        "raw_registry",
        "raw_permission_catalog",
        "raw_tenant_budget_policy",
        "raw_revision",
        "raw_payload",
        "raw_manifest",
    ):
        assert references[field] == getattr(consumer.original, field)
    assert compatibility["raw_record"] == consumer.original.raw_record
    assert compatibility["evidence_paths"] == dict(consumer.original.evidence_paths)
    assert compatibility["historical_manifest_inputs"] == {}
    for arguments in (compatibility, archives):
        assert arguments["raw_manifest"] == consumer.original.raw_manifest
        assert arguments["payload_paths"] == dict(consumer.original.payload_paths)
        assert arguments["configuration_schema_bytes"] == consumer.schema
    assert value.schema == consumer.schema


def test_original_history_and_artifact_maps_are_forwarded_without_substitution(consumer):
    history = owner.FoundationHistoryInput(
        b'{"historical":true}', b'{"signature":"modeled"}', b"modeled-public-key", b"modeled-bundle"
    )
    key = owner._digest(history.raw_manifest)
    original = dataclasses.replace(
        consumer.original,
        historical_manifest_inputs=((key, history),),
        artifact_bytes_by_id=(("original-artifact", b"original-content"),),
        evidence_paths=(("e" * 64, "original-evidence"),),
    )
    owner._verify(
        original, consumer.target, Path("/unit-only-unused-cosign"), cancel_event=threading.Event()
    )
    references, compatibility, _ = [arguments for _, arguments in consumer.calls]
    assert references["artifact_bytes_by_id"] == {"original-artifact": b"original-content"}
    assert compatibility["evidence_paths"] == {"e" * 64: "original-evidence"}
    assert compatibility["historical_manifest_inputs"] == {
        key: dict(
            raw_manifest=history.raw_manifest,
            detached_signature=strict_json(history.detached_signature),
            public_key_pem=history.public_key_pem,
            bundle_bytes=history.bundle_bytes,
        )
    }


def test_schema_mirror_mismatch_stops_before_release_artifact_reads(consumer, monkeypatch):
    actual = owner.configuration_artifacts._verify_configuration_references

    def changed(**arguments):
        result, snapshot = actual(**arguments)
        return result, (*snapshot[:2], b"changed-schema")

    monkeypatch.setattr(owner.configuration_artifacts, "_verify_configuration_references", changed)
    with pytest.raises(ValueError, match="foundation_schema_mirror"):
        owner._verify(
            consumer.original,
            consumer.target,
            Path("/unit-only-unused-cosign"),
            cancel_event=threading.Event(),
        )
    assert [name for name, _ in consumer.calls] == ["references"]


@pytest.mark.parametrize(
    "mutation",
    [
        "dependency",
        "postcondition",
        "missing-unit",
        "upgrade",
        "target",
        "encoding",
        "chart-values",
    ],
)
def test_full_plan_and_target_cannot_be_replaced_by_foundation_subset(consumer, mutation):
    plan = copy.deepcopy(consumer.plan)
    other = next(row for row in plan["instances"] if row["unit_id"] == "core")
    target = dict(consumer.target)
    if mutation == "dependency":
        other["needs"] = []
    elif mutation == "postcondition":
        other["postcondition_ids"] = []
    elif mutation == "missing-unit":
        plan["instances"].remove(other)
    elif mutation == "upgrade":
        plan["upgrade_from"] = {}
    elif mutation == "target":
        target["owner_id"] = "other-owner"
    elif mutation == "chart-values":
        next(row for row in plan["instances"] if row["unit_id"] == "foundation")[
            "values_digest"
        ] = "f" * 64
    raw = canonical_json(plan) + (b"\n" if mutation == "encoding" else b"")
    with pytest.raises((ValueError, ValidationError)):
        owner._verify(
            dataclasses.replace(consumer.original, raw_plan=raw),
            target,
            Path("/unit-only-unused-cosign"),
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize("stage", ["references", "compatibility", "archives"])
def test_upstream_rejection_stops_composition_without_skipping_originals(
    consumer, monkeypatch, stage
):
    def reject(**arguments):
        consumer.calls.append((stage, arguments))
        raise ValueError("modeled upstream rejection")

    if stage == "references":
        monkeypatch.setattr(
            owner.configuration_artifacts, "_verify_configuration_references", reject
        )
    else:
        monkeypatch.setattr(owner, "verify_release_" + stage, reject)
    with pytest.raises(ValueError, match="modeled upstream rejection"):
        owner._verify(
            consumer.original,
            consumer.target,
            Path("/unit-only-unused-cosign"),
            cancel_event=threading.Event(),
        )
    stages = ["references", "compatibility", "archives"]
    assert [name for name, _ in consumer.calls] == stages[: stages.index(stage) + 1]
