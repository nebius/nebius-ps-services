"""Closed original carriers, exact chart closure and full-render boundary controls."""

import copy
import dataclasses
import threading

import pytest
from tests.fixtures.foundation_apply import archive, documents

from ai_support.contracts import canonical_json
from ai_support.deployment_control import foundation_inputs as owner


@pytest.fixture
def fixture(tmp_path):
    return documents(tmp_path)


def test_original_carrier_is_closed_frozen_and_has_no_qualification(fixture):
    assert owner._capture(fixture.original) is fixture.original
    with pytest.raises(dataclasses.FrozenInstanceError):
        fixture.original.raw_plan = b"{}"
    assert not hasattr(fixture.original, "approved")
    for value in ({}, object(), lambda: fixture.original):
        with pytest.raises(ValueError):
            owner._capture(value)


@pytest.mark.parametrize(
    "field",
    [
        "raw_registry",
        "raw_plan",
        "release_trust_policy",
        "raw_manifest",
        "raw_payload",
        "raw_record",
    ],
)
def test_empty_oversized_mutable_original_bytes_fail(fixture, field):
    for value in (b"", bytearray(b"{}"), b"x" * (owner.MAX_BYTES + 1)):
        with pytest.raises(ValueError):
            owner._capture(dataclasses.replace(fixture.original, **{field: value}))


@pytest.mark.parametrize(
    "field",
    ["payload_paths", "evidence_paths", "historical_manifest_inputs", "artifact_bytes_by_id"],
)
def test_mutable_or_duplicate_file_maps_fail(fixture, field):
    for value in ([], {"key": "value"}, (("key", "value"), ("key", "value"))):
        with pytest.raises(ValueError):
            owner._capture(dataclasses.replace(fixture.original, **{field: value}))


def test_chart_has_nine_members_eight_exact_bytes_and_complete_metadata(fixture):
    cancel_event = threading.Event()
    assert len(owner._chart_equivalence(fixture.prepared.chart, cancel_event=cancel_event)) == 9
    members = dict(fixture.members)
    members["Chart.yaml"] = canonical_json(
        owner._chart_metadata(members["Chart.yaml"], cancel_event=cancel_event)[0]
    )
    assert members["Chart.yaml"] != fixture.members["Chart.yaml"]
    owner._chart_equivalence(archive(members), cancel_event=cancel_event)
    members["Chart.yaml"] += b"\nname: duplicate\n"
    with pytest.raises(ValueError):
        owner._chart_equivalence(archive(members), cancel_event=cancel_event)


@pytest.mark.parametrize(
    "mutation", ["extra", "missing", "template", "metadata", "dependency", "stream"]
)
def test_archive_rejects_changed_or_surplus_semantics(fixture, mutation):
    cancel_event = threading.Event()
    members = dict(fixture.members)
    if mutation == "extra":
        members["crds/injected.yaml"] = b"{}"
    elif mutation == "missing":
        del members["README.md"]
    elif mutation == "template":
        members["templates/quotas.yaml"] += b"changed"
    elif mutation == "metadata":
        members["Chart.yaml"] = members["Chart.yaml"].replace(b"Offline", b"Changed")
    elif mutation == "dependency":
        members["Chart.yaml"] += b"\ndependencies: [{name: injected}]\n"
    raw = archive(members)
    if mutation == "stream":
        raw += raw
    with pytest.raises(ValueError):
        owner._chart_equivalence(raw, cancel_event=cancel_event)


@pytest.mark.parametrize("mutation", ["control", "extra", "quota", "owner", "plan"])
def test_render_rejects_control_namespace_wrong_spec_or_subset_plan(fixture, mutation):
    owner._normalize_render(fixture.prepared, fixture.objects)
    objects = copy.deepcopy(fixture.objects)
    prepared = fixture.prepared
    if mutation == "control":
        next(row for row in objects if row["kind"] == "Namespace")["metadata"]["name"] = "control"
    elif mutation == "extra":
        objects += (objects[0],)
    elif mutation == "quota":
        next(row for row in objects if row["kind"] == "ResourceQuota")["spec"]["hard"]["pods"] = (
            "21"
        )
    elif mutation == "owner":
        objects[0]["metadata"]["annotations"]["aep.nebius.com/owner-id"] = "foreign"
    else:
        prepared = dataclasses.replace(
            prepared, plan=canonical_json({"deployment_id": "deployment", "rendered_resources": []})
        )
    with pytest.raises(ValueError):
        owner._normalize_render(prepared, objects)
