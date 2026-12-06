"""Real route and schema checks with isolated storage; no PostgreSQL/RLS claim."""

import copy
import hashlib
import json
import re
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from ai_support import api as public_api
from ai_support.cloud_workspaces import service
from ai_support.contracts import ContractRegistry, canonical_json

BASE = "/v1/tenants/tenant/projects/project/workspaces/workspace"
ROUTES = {"members": "WorkspaceMembership", "capability-selection": "WorkspaceCapabilitySelection"}


class Store:
    def __init__(self):
        self.queries = []
        self.workspace = {"capability_selection_revision": 2}
        scope = {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "cloud_workspace_id": "workspace",
        }
        self.membership = {
            **scope,
            "revision": 0,
            "members": [{"principal_id": "owner", "role": "owner"}],
        }
        self.selections = {}
        for revision in (1, 2, 3):
            value = {
                **scope,
                "revision": revision,
                "installation_ids": [],
                "tool_selections": [],
                "denial_generation": 0,
            }
            value["digest"] = hashlib.sha256(canonical_json(value)).hexdigest()
            self.selections[revision] = value

    def execute(self, query, values):
        self.queries.append((query, values))
        assert query.startswith("SELECT record FROM aep.")
        assert values[:3] == ("tenant", "project", "workspace")
        if "FROM aep.cloud_workspaces " in query:
            value = self.workspace
        elif "FROM aep.workspace_memberships " in query:
            value = self.membership
        else:
            assert "FROM aep.workspace_capability_selections " in query
            value = self.selections.get(values[3])
        return SimpleNamespace(fetchone=lambda: None if value is None else (copy.deepcopy(value),))


@pytest.fixture
def api():
    state = SimpleNamespace(store=Store(), authority_error=None, after_read=None, entered=0)
    state.session = {
        "tenant_id": "tenant",
        "principal_id": "owner",
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "project_permissions": {"permissions": ["project.workspaces.read"]},
    }

    class Owner:
        @contextmanager
        def session(self, request, project, tenant, *, content):
            state.entered += 1
            assert (project, tenant, content) == ("project", "tenant", True)
            if state.authority_error:
                raise HTTPException(state.authority_error)
            yield state.store, state.session, {project}
            if state.after_read:
                raise HTTPException(state.after_read)

    registry = ContractRegistry()

    def output(definition, value):
        return registry.validate(definition, value)

    def query(request):
        if request.query_params:
            raise HTTPException(400)

    app = FastAPI()
    service.install_routes(
        app, Owner(), body=None, query=query, output=output, admitted_response=None, origin=None
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        yield state, client, app


@pytest.mark.parametrize("suffix", ROUTES)
def test_returns_exact_stored_metadata_without_mutation(api, suffix):
    state, client, _ = api
    before = copy.deepcopy((state.store.workspace, state.store.membership, state.store.selections))
    result = client.get(BASE + "/" + suffix)
    expected = state.store.membership if suffix == "members" else state.store.selections[2]
    assert result.status_code == 200 and result.json() == expected
    assert (state.store.workspace, state.store.membership, state.store.selections) == before
    assert len(state.store.queries) == 2


@pytest.fixture
def application_output(api, monkeypatch, tmp_path):
    """Use the actual application response helper; isolate only external owners."""
    state, _, _ = api
    monkeypatch.setattr(public_api, "DomainPool", lambda *_: None)
    monkeypatch.setattr(public_api, "KubernetesCredentialResolver", lambda *_: None)
    recovery = tmp_path / "recovery.json"
    recovery.write_text('{"recovery_generation":"fixture-generation"}')
    recovery.chmod(0o600)

    @contextmanager
    def session(_self, _request, project, tenant, *, content):
        assert (project, tenant, content) == ("project", "tenant", True)
        yield state.store, state.session, {project}

    monkeypatch.setattr(public_api.Domain, "session", session)
    app = public_api.create_app(
        {
            "deployment_id": "fixture-release",
            "public_origin": "https://example.invalid",
            "contracts_dir": str(Path(__file__).parents[2] / "docs/contracts"),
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
        },
        cancel_event=threading.Event(),
    )
    endpoints = {route.operation_id: route.endpoint for route in app.routes}

    def get(suffix, supplied):
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "scheme": "https",
                "path": BASE + "/" + suffix,
                "query_string": b"",
                "headers": [(b"x-request-id", supplied.encode())],
                "server": ("example.invalid", 443),
            }
        )
        operation = (
            "get_workspace_members" if suffix == "members" else "get_workspace_capability_selection"
        )
        return endpoints[operation](request, "tenant", "project", "workspace")

    return state, get


@pytest.mark.parametrize("suffix", ROUTES)
def test_application_output_issues_distinct_ids_independent_of_caller(application_output, suffix):
    state, get = application_output
    expected = state.store.membership if suffix == "members" else state.store.selections[2]
    before = copy.deepcopy((state.store.workspace, state.store.membership, state.store.selections))
    caller_value = "caller-controlled-correlation"
    first, second = get(suffix, caller_value), get(suffix, caller_value)
    for response in (first, second):
        assert response.status_code == 200 and json.loads(response.body) == expected
        issued = response.headers["X-Request-ID"]
        assert re.fullmatch(r"[0-9a-f]{32}", issued)
        assert issued != caller_value
    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]
    assert (state.store.workspace, state.store.membership, state.store.selections) == before


@pytest.mark.parametrize("suffix", ROUTES)
def test_application_output_validates_before_issuing_id(application_output, monkeypatch, suffix):
    state, get = application_output
    target = state.store.membership if suffix == "members" else state.store.selections[2]
    target["unexpected"] = "invalid stored metadata"
    generated = []
    monkeypatch.setattr(
        public_api.secrets, "token_hex", lambda size: generated.append(size) or "a" * (size * 2)
    )
    with pytest.raises(ValueError):
        get(suffix, "caller-controlled-correlation")
    assert generated == []


def test_selection_uses_recorded_head_not_highest_revision(api):
    state, client, _ = api
    assert client.get(BASE + "/capability-selection").json() == state.store.selections[2]
    state.store.workspace["capability_selection_revision"] = 1
    assert client.get(BASE + "/capability-selection").json() == state.store.selections[1]


@pytest.mark.parametrize("suffix", ROUTES)
@pytest.mark.parametrize(
    "permissions", [None, {"permissions": []}, {"permissions": ["project.workspaces.create"]}]
)
def test_read_permission_is_independent_of_creation(api, suffix, permissions):
    state, client, _ = api
    state.session["project_permissions"] = permissions
    assert client.get(BASE + "/" + suffix).status_code == 403
    assert state.store.queries == []


@pytest.mark.parametrize("suffix", ROUTES)
@pytest.mark.parametrize("status", [401, 403, 404])
def test_current_authority_precedes_storage(api, suffix, status):
    state, client, _ = api
    state.authority_error = status
    assert client.get(BASE + "/" + suffix).status_code == status
    assert state.store.queries == []


@pytest.mark.parametrize("suffix", ROUTES)
def test_expired_session_and_post_read_authority_failure_do_not_publish(api, suffix):
    state, client, _ = api
    state.session["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    assert client.get(BASE + "/" + suffix).status_code == 401
    assert state.store.queries == []
    state.session["expires_at"] = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    state.after_read = 401
    assert client.get(BASE + "/" + suffix).status_code == 401


@pytest.mark.parametrize("suffix", ROUTES)
def test_inaccessible_workspace_never_reads_child_metadata(api, suffix):
    state, client, _ = api
    state.store.workspace = None
    assert client.get(BASE + "/" + suffix).status_code == 404
    assert len(state.store.queries) == 1


@pytest.mark.parametrize("suffix", ROUTES)
def test_missing_stored_record_never_fabricates_empty_metadata(api, suffix):
    state, client, _ = api
    state.store.membership = None
    state.store.selections.clear()
    assert client.get(BASE + "/" + suffix).status_code == 500


@pytest.mark.parametrize("suffix", ROUTES)
def test_schema_invalid_stored_record_is_not_returned(api, suffix):
    state, client, _ = api
    target = state.store.membership if suffix == "members" else state.store.selections[2]
    target["unexpected"] = "must not be exposed"
    assert client.get(BASE + "/" + suffix).status_code == 500


@pytest.mark.parametrize("suffix", ROUTES)
@pytest.mark.parametrize("query", ["?unknown=1", "?revision=1", "?principal_id=peer", "?x=1&x=2"])
def test_no_query_selector_can_override_stored_scope_or_head(api, suffix, query):
    state, client, _ = api
    assert client.get(BASE + "/" + suffix + query).status_code == 400
    assert state.entered == 0 and state.store.queries == []


@pytest.mark.parametrize("suffix", ROUTES)
@pytest.mark.parametrize("identity", ["bad%00id", "x" * 513])
def test_invalid_workspace_identity_is_rejected(api, suffix, identity):
    state, client, _ = api
    assert client.get(BASE.rsplit("/", 1)[0] + "/" + identity + "/" + suffix).status_code == 422
    assert state.store.queries == []


@pytest.mark.parametrize("part", ["tenant", "project", "workspace"])
def test_members_path_obeys_its_declared_identifier_pattern(api, part):
    state, client, _ = api
    path = "/".join("bad.value" if segment == part else segment for segment in BASE.split("/"))
    assert client.get(path + "/members").status_code == 422
    assert state.entered == 0


def test_registered_routes_match_existing_public_operations(api):
    _, _, app = api
    paths = json.loads((Path(__file__).parents[2] / "docs/contracts/openapi.json").read_text())[
        "paths"
    ]
    operations = {"get_workspace_members", "get_workspace_capability_selection"}
    actual = {
        route.operation_id: route.path
        for route in app.routes
        if getattr(route, "operation_id", None) in operations
    }
    assert set(actual) == operations
    for operation, path in actual.items():
        declared = paths[path]["get"]
        assert declared["operationId"] == operation
        assert declared["x-access-permissions"] == ["project.workspaces.read"]
