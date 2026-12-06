"""Independent malformed/partial/stale release and resource controls."""

import base64
import copy
import gzip
import threading

import pytest
from tests.fixtures.foundation_apply import documents, stored_release

from ai_support.contracts import canonical_json
from ai_support.deployment_control import foundation_observation as owner


@pytest.fixture
def fixture(tmp_path):
    return documents(tmp_path)


@pytest.mark.parametrize(
    ("left", "right"),
    [("1000m", "1"), ("1Gi", "1073741824"), ("1e3", "1000"), ("0.5", "500m"), ("1u", "0.000001")],
)
def test_quantity_exact_numeric_equality(left, right):
    assert owner._quantity(left) == owner._quantity(right)


@pytest.mark.parametrize("value", ["-1", "nan", "inf", "1.1.1", "1e9999", True, 1, "1 Mi", "0x10"])
def test_quantity_rejects_invalid(value):
    with pytest.raises(ValueError):
        owner._quantity(value)


def test_render_rejects_duplicate_alias_and_missing_document(fixture):
    assert len(owner._documents(fixture.render)) == 14
    for raw in (
        fixture.render.replace(b'"kind":', b'"kind":"Namespace","kind":', 1),
        b"---\na: &value {}\nb: *value\n",
        fixture.render.split(b"\n---\n", 1)[1],
    ):
        with pytest.raises(ValueError):
            owner._documents(raw)


def test_stored_release_requires_actual_record_not_exit_code(fixture):
    cancel_event = threading.Event()
    secret, _ = stored_release(fixture, "a" * 64, cancel_event=cancel_event)
    pin = owner._release(
        secret,
        fixture.instance,
        "a" * 64,
        fixture.prepared.values,
        fixture.objects,
        fixture.members,
        owner._chart_metadata(fixture.members["Chart.yaml"], cancel_event=cancel_event)[0],
        cancel_event=cancel_event,
    )
    assert pin["uid"] == "release-uid"
    assert "data" not in pin


@pytest.mark.parametrize(
    "change",
    [
        "pending",
        "revision",
        "description",
        "values",
        "manifest",
        "chart-template",
        "chart-metadata",
        "chart-extra",
        "hook",
    ],
)
def test_release_semantic_mutations_fail(fixture, change):
    cancel_event = threading.Event()
    secret, release = stored_release(fixture, "a" * 64, cancel_event=cancel_event)
    if change == "pending":
        release["info"]["status"] = "pending-install"
    elif change == "revision":
        release["version"] = 2
    elif change == "description":
        release["info"]["description"] = "unbound"
    elif change == "values":
        release["config"]["owner_id"] = "foreign"
    elif change == "manifest":
        release["manifest"] = fixture.render.split(b"\n---\n", 1)[1].decode()
    elif change == "chart-template":
        release["chart"]["templates"][0]["data"] = base64.b64encode(b"changed").decode()
    elif change == "chart-metadata":
        release["chart"]["metadata"]["description"] = "changed"
    elif change == "chart-extra":
        release["chart"]["files"].append({"name": "CRD.yaml", "data": "eA=="})
    else:
        release["hooks"] = [{"name": "injected"}]
    secret["data"]["release"] = base64.b64encode(
        base64.b64encode(gzip.compress(canonical_json(release)))
    ).decode()
    with pytest.raises(ValueError):
        owner._release(
            secret,
            fixture.instance,
            "a" * 64,
            fixture.prepared.values,
            fixture.objects,
            fixture.members,
            owner._chart_metadata(fixture.members["Chart.yaml"], cancel_event=cancel_event)[0],
            cancel_event=cancel_event,
        )


@pytest.mark.parametrize(
    "change", ["uid", "owner", "delete", "release", "quota", "scopes", "policy"]
)
def test_current_resource_requires_exact_spec_and_ownership(fixture, change):
    expected = next(
        row
        for row in fixture.objects
        if row["kind"] == ("NetworkPolicy" if change == "policy" else "ResourceQuota")
    )
    actual = copy.deepcopy(expected)
    actual["metadata"].update(uid="uid", resourceVersion="4")
    actual["metadata"]["annotations"].update(
        {"meta.helm.sh/release-name": "foundation", "meta.helm.sh/release-namespace": "control"}
    )
    assert owner._resource(expected, actual, fixture.instance)["uid"] == "uid"
    if change == "uid":
        actual["metadata"].pop("uid")
    elif change == "owner":
        actual["metadata"]["annotations"]["aep.nebius.com/owner-id"] = "foreign"
    elif change == "delete":
        actual["metadata"]["deletionTimestamp"] = "now"
    elif change == "release":
        actual["metadata"]["annotations"]["meta.helm.sh/release-name"] = "foreign"
    elif change == "quota":
        actual["spec"]["hard"]["pods"] = "21"
    elif change == "scopes":
        actual["spec"]["scopes"] = ["BestEffort"]
    else:
        actual["spec"]["egress"] = [{}]
    with pytest.raises(ValueError):
        owner._resource(expected, actual, fixture.instance)
