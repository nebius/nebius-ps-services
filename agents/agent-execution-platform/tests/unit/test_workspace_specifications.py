"""Unassessed specification identity and independent permission boundaries."""

import copy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.cloud_workspaces.specifications import (
    SpecificationDrafts,
    checked_identity,
    source_identity,
)
from ai_support.contracts import canonical_json


def source():
    return {
        "revision_id": "revision-one",
        "manifest_digest": "a" * 64,
        "manifest": {
            "entries": [
                {"file_id": "file-one", "artifact_id": "artifact-one", "sha256": "b" * 64},
                {"file_id": "file-two", "artifact_id": "artifact-two", "sha256": "c" * 64},
            ]
        },
    }


def request():
    return {
        "source_revision_id": "revision-one",
        "requirements_artifact_id": "artifact-one",
        "design_artifact_id": "artifact-two",
        "acceptance_ids": ["AC-2", "AC-1"],
    }


def test_semantic_identity_exact_fields_aliases_order_and_detachment():
    value, revision = request(), source()
    before = copy.deepcopy((value, revision))
    pins = source_identity(("tenant", "project", "workspace"), value, revision)
    assert pins == {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "cloud_workspace_id": "workspace",
        "source_revision_id": "revision-one",
        "source_manifest_digest": "a" * 64,
        "requirements": {"file_id": "file-one", "artifact_id": "artifact-one", "sha256": "b" * 64},
        "design": {"file_id": "file-two", "artifact_id": "artifact-two", "sha256": "c" * 64},
        "acceptance_ids": ["AC-2", "AC-1"],
    }
    revision["manifest"]["entries"].append(copy.deepcopy(revision["manifest"]["entries"][0]))
    assert source_identity(("tenant", "project", "workspace"), value, revision) == pins
    value["acceptance_ids"].reverse()
    assert canonical_json(
        source_identity(("tenant", "project", "workspace"), value, revision)
    ) != canonical_json(pins)
    assert pins["acceptance_ids"] == before[0]["acceptance_ids"]
    pins["requirements"]["sha256"] = "d" * 64
    assert revision["manifest"]["entries"][0]["sha256"] == "b" * 64


def test_same_artifact_is_valid_but_inconsistent_or_missing_identity_is_rejected():
    value, revision = request(), source()
    value["design_artifact_id"] = value["requirements_artifact_id"]
    result = source_identity(("tenant", "project", "workspace"), value, revision)
    assert result["requirements"] == result["design"]
    revision["manifest"]["entries"][1]["artifact_id"] = "artifact-one"
    with pytest.raises(HTTPException) as error:
        source_identity(("tenant", "project", "workspace"), value, revision)
    assert error.value.status_code == 409
    value["requirements_artifact_id"] = "missing"
    with pytest.raises(HTTPException) as error:
        source_identity(("tenant", "project", "workspace"), value, source())
    assert error.value.status_code == 404


@pytest.mark.parametrize("value", ["", "a" * 513, "bad\x00id", "bad\ud800id", True, 1, None])
def test_identifiers_are_bounded_strict_utf8(value):
    with pytest.raises(HTTPException) as error:
        checked_identity(value)
    assert error.value.status_code == 422


@pytest.mark.parametrize("value", ["a", "é" * 512, "opaque / id"])
def test_identifiers_preserve_valid_opaque_values(value):
    assert checked_identity(value) == value


@pytest.mark.parametrize(
    "granted,write,allowed",
    [("read", False, True), ("read", True, False), ("write", True, True), ("write", False, False)],
)
def test_read_and_write_are_independent_and_denial_performs_zero_sql(granted, write, allowed):
    calls = []

    def execute(*args):
        calls.append(args)
        return SimpleNamespace(
            fetchone=lambda: (
                {"owner_principal_id": "person", "state": "active", "visibility": "private"},
            )
        )

    session = {
        "tenant_id": "tenant",
        "principal_id": "person",
        "expires_at": (datetime.now(UTC) + timedelta(minutes=1)).isoformat(),
        "project_permissions": {"permissions": ["project.specifications." + granted]},
    }
    service = SpecificationDrafts(
        SimpleNamespace(execute=execute), None, session, "project", "workspace"
    )
    if allowed:
        service.authorize(write=write, lock=True)
        assert len(calls) == 2
        assert calls[0][0].endswith("FOR UPDATE") and not calls[1][0].endswith("FOR UPDATE")
    else:
        with pytest.raises(HTTPException) as error:
            service.authorize(write=write, lock=True)
        assert error.value.status_code == 403 and calls == []
