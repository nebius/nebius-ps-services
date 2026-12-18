"""Catalog/API regressions with isolated session custody; real DB proof is separate."""

import copy
import hashlib
import json
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from ai_support import api
from ai_support.agents.specialist_contracts import SpecialistContracts
from ai_support.contracts import canonical_json

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def catalog_api(monkeypatch, tmp_path):
    state = SimpleNamespace(
        denied=False,
        calls=[],
        session={
            "tenant_id": "tenant-one",
            "principal_id": "person-one",
            "authorization_revision": 1,
            "governance_permissions": [],
            "project_permissions": {
                "application_project_id": "project-one",
                "authorization_revision": 1,
                "permissions": ["project.agents.read"],
            },
        },
    )
    monkeypatch.setattr(api, "DomainPool", lambda *_: None)
    monkeypatch.setattr(api, "KubernetesCredentialResolver", lambda *_: None)
    recovery = tmp_path / "recovery.json"
    recovery.write_text('{"recovery_generation":"fixture-generation"}')
    recovery.chmod(0o600)

    @contextmanager
    def session(_self, request, project, tenant, *, content):
        state.calls.append((project, tenant, content))
        if state.denied:
            raise HTTPException(403)
        yield None, copy.deepcopy(state.session), {"project-one"}

    monkeypatch.setattr(api.Domain, "session", session)
    settings = {
        "deployment_id": "fixture-release",
        "public_origin": "https://example.invalid",
        "contracts_dir": str(ROOT / "docs/contracts"),
        "database_urls": {"application_db": "unused"},
        "database_binding": {"database_name": "application_db"},
        "session_secret": bytes(32),
        "kubernetes_runtime": {
            "api_origin": "https://example.invalid",
            "namespace": "fixture",
            "ca_file": str(tmp_path / "unused-ca"),
            "token_file": str(tmp_path / "unused-token"),
        },
        "recovery_generation_file": str(recovery),
    }

    def build():
        app = api.create_app(settings, cancel_event=threading.Event())
        endpoints = {route.operation_id: route.endpoint for route in app.routes}
        assert "list_agent_profiles" in endpoints, "Canonical profile endpoint is not implemented"
        return endpoints["list_agent_profiles"]

    def get(query="", *, endpoint=None):
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "scheme": "https",
                "path": "/v1/tenants/tenant-one/projects/project-one/agent-profiles",
                "query_string": query.encode(),
                "headers": [],
                "server": ("example.invalid", 443),
            }
        )
        result = (endpoint or state.endpoint)(request, "tenant-one", "project-one")
        return json.loads(result.body)

    state.endpoint = build()
    return state, get, build


def test_complete_catalog_and_detached_results():
    owner = SpecialistContracts()
    expected = json.loads((ROOT / "docs/contracts/agent-templates.json").read_text())["profiles"]
    actual = owner.profiles()
    assert sorted(actual, key=lambda p: p["profile_id"]) == sorted(
        expected, key=lambda p: p["profile_id"]
    )
    assert len(actual) == 9 and len({p["template_id"] for p in actual}) == 5
    actual[0]["examples"].clear()
    assert owner.profiles()[0]["examples"]


def test_route_uses_current_project_authority_and_bounded_complete_pages(catalog_api):
    state, get, _ = catalog_api
    expected = {p["profile_id"] for p in SpecialistContracts().profiles()}
    seen, cursor = [], None
    for _ in range(10):
        result = get("limit=2" + ("&cursor=" + cursor if cursor else ""))
        assert len(result["items"]) <= 2
        seen += [p["profile_id"] for p in result["items"]]
        cursor = result["next_cursor"]
        if cursor is None:
            break
        assert len(cursor) <= 512
    assert len(seen) == len(set(seen)) == 9 and set(seen) == expected
    assert state.calls and all(call == ("project-one", "tenant-one", True) for call in state.calls)
    assert get()["next_cursor"] is None


@pytest.mark.parametrize("permission", [None, "project.view", "project.agents.manage"])
def test_governance_or_other_permissions_do_not_grant_catalog(catalog_api, permission):
    state, get, _ = catalog_api
    state.session["governance_permissions"] = ["tenant.projects.manage"]
    state.session["project_permissions"]["permissions"] = [permission] if permission else []
    with pytest.raises(HTTPException) as error:
        get()
    assert error.value.status_code == 403


@pytest.mark.parametrize(
    "query", ["limit=0", "limit=101", "limit=1&limit=2", "cursor=", "unknown=1", "cursor=forged"]
)
def test_invalid_page_inputs_fail_closed(catalog_api, query):
    _, get, _ = catalog_api
    with pytest.raises(HTTPException) as error:
        get(query)
    assert error.value.status_code == 400


@pytest.mark.parametrize("change", ["principal", "project_revision", "tenant_revision", "denied"])
def test_continuation_rechecks_current_authority(catalog_api, change):
    state, get, _ = catalog_api
    cursor = get("limit=1")["next_cursor"]
    if change == "principal":
        state.session["principal_id"] = "another-person"
    elif change == "project_revision":
        state.session["project_permissions"]["authorization_revision"] += 1
    elif change == "tenant_revision":
        state.session["authorization_revision"] += 1
    else:
        state.denied = True
    with pytest.raises(HTTPException) as error:
        get("cursor=" + cursor)
    assert error.value.status_code == (403 if change == "denied" else 400)


def _digest(profile):
    content = {key: value for key, value in profile.items() if key != "digest"}
    return hashlib.sha256(canonical_json(content)).hexdigest()


@pytest.mark.parametrize("case", ["instructions", "purpose", "digest", "revision", "custom"])
def test_reject_inconsistent_release_before_publishing_profiles(catalog_api, monkeypatch, case):
    _, _, build = catalog_api
    original = SpecialistContracts.profiles

    def changed(self):
        profiles = original(self)
        profile = profiles[0]
        if case == "custom":
            profile["profile_id"] = "custom"
            profile["digest"] = _digest(profile)
        elif case == "revision":
            profile["revision"] = 1.0
            profile["digest"] = _digest(profile)
        elif case == "digest":
            profile["digest"] = "0" * 64
        else:
            profile[case] += " Changed content."
        return profiles

    monkeypatch.setattr(SpecialistContracts, "profiles", changed)
    with pytest.raises(ValueError, match="Invalid release agent profile"):
        build()


def test_continuation_is_bound_to_catalog_content(catalog_api, monkeypatch):
    _, get, build = catalog_api
    cursor = get("limit=1")["next_cursor"]
    original = SpecialistContracts.profiles

    def changed(self):
        profiles = original(self)
        profiles[0]["name"] = "New release content"
        profiles[0]["digest"] = _digest(profiles[0])
        return profiles

    monkeypatch.setattr(SpecialistContracts, "profiles", changed)
    with pytest.raises(HTTPException) as error:
        get("cursor=" + cursor, endpoint=build())
    assert error.value.status_code == 400
