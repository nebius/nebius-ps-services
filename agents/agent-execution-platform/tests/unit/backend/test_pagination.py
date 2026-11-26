"""Cursor authenticity, compact scope binding and strict query admission."""

import copy
import hashlib
import secrets
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from ai_support.pagination import Page
from ai_support.security import seal


def request(parameters=()):
    return Request({"type": "http", "query_string": urlencode(parameters).encode()})


@pytest.fixture
def context():
    return secrets.token_bytes(32), {
        "tenant_id": "tenant-" + "x" * 505,
        "principal_id": "person-" + "y" * 505,
        "authorization_revision": 1,
        "governance_permissions": [],
        "project_permissions": None,
    }


@pytest.mark.parametrize(
    "parameters",
    [
        [("limit", "0")],
        [("limit", "101")],
        [("limit", "-1")],
        [("limit", "1.0")],
        [("limit", "true")],
        [("limit", " 1")],
        [("limit", "")],
        [("limit", "1"), ("limit", "2")],
        [("cursor", ""), ("cursor", "")],
        [("cursor", "")],
        [("cursor", "x" * 513)],
        [("cursor", "malformed")],
        [("other", "1")],
    ],
)
def test_query_admission(context, parameters):
    key, session = context
    with pytest.raises(HTTPException) as caught:
        Page(request(parameters), key, session, set(), "projects")
    assert caught.value.status_code == 400


def test_default_limit_and_authenticated_compact_boundary(context):
    key, session = context
    page = Page(request(), key, session, {"a" * 512}, "projects")
    rows = [(hashlib.sha256(str(i).encode()).digest(), {"id": i}) for i in range(51)]
    value = page.response(rows)
    assert len(value["items"]) == 50
    cursor = value["next_cursor"]
    assert 1 <= len(cursor) <= 512
    continued = Page(request({"cursor": cursor}), key, session, {"a" * 512}, "projects")
    assert continued.after == rows[49][0]
    assert continued.response(rows[:50])["next_cursor"] is None
    assert continued.response([]) == {"items": [], "next_cursor": None}
    tampered = ("A" if cursor[0] != "A" else "B") + cursor[1:]
    with pytest.raises(HTTPException) as caught:
        Page(request({"cursor": tampered}), key, session, {"a" * 512}, "projects")
    assert caught.value.status_code == 400


@pytest.mark.parametrize(
    "changed",
    ["tenant", "principal", "project", "collection", "revision", "visible", "permission"],
)
def test_cursor_rejects_foreign_or_changed_current_authority(context, changed):
    key, session = context
    session["project_permissions"] = {
        "application_project_id": "project-a",
        "authorization_revision": 1,
        "permissions": ["project.models.read"],
    }
    visible = {"project-a", "project-b"}
    page = Page(request({"limit": "1"}), key, session, visible, "models", "project-a")
    cursor = page.response([(b"a" * 32, {}), (b"b" * 32, {})])["next_cursor"]
    altered = copy.deepcopy(session)
    project, collection = "project-a", "models"
    if changed == "tenant":
        altered["tenant_id"] = "another-tenant"
    elif changed == "principal":
        altered["principal_id"] = "another-principal"
    elif changed == "project":
        project = "project-b"
    elif changed == "collection":
        collection = "projects"
    elif changed == "revision":
        altered["authorization_revision"] += 1
    elif changed == "visible":
        visible.remove("project-b")
    else:
        altered["project_permissions"]["permissions"] = []
    with pytest.raises(HTTPException) as caught:
        Page(request({"cursor": cursor}), key, altered, visible, collection, project)
    assert caught.value.status_code == 400


@pytest.mark.parametrize("payload", [None, [], {"scope": "other", "after": "0" * 64}])
def test_authenticated_wrong_shape_is_rejected(context, payload):
    key, session = context
    cursor = seal(key, "list-page-v1", payload)
    with pytest.raises(HTTPException) as caught:
        Page(request({"cursor": cursor}), key, session, set(), "projects")
    assert caught.value.status_code == 400
