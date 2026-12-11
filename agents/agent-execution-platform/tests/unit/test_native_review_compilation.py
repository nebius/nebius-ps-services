"""Constructed context tests prove owner ordering; native tests prove actual admission."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from starlette.exceptions import HTTPException
from starlette.requests import Request
from tests.unit.test_configuration_native_resources import (
    artifact_revision,
    candidate,
    repository_revision,
    selection,
)

from ai_support.contracts import ContractRegistry
from ai_support.domain import Domain
from ai_support.native_profiles import review_compilation as owner


def invocation(monkeypatch, *, deny=None, missing=False, kind="native_integration_profile"):

    case = candidate()
    if kind in {"repository_binding", "artifact_destination"}:
        make_revision = repository_revision if kind == "repository_binding" else artifact_revision
        binding, observed = make_revision(case["scope"])
        case.update(raw_selection=selection([binding]), revisions=(observed,))
    revision = case["revisions"][0]
    repository = kind == "repository_binding"
    identity = getattr(
        revision,
        {
            "repository_binding": "repository_id",
            "artifact_destination": "destination_id",
            "native_integration_profile": "profile_id",
        }[kind],
    )
    domain = object.__new__(Domain)
    domain.registry = ContractRegistry()
    request = Request({"type": "http", "headers": []})
    events = []
    row = (
        revision.tenant_id,
        revision.application_project_id,
        revision.environment_id,
        identity,
        revision.revision,
        revision.configuration_bytes,
        revision.configuration_digest,
        revision.connection_id,
        *((revision.provider_api_connection_id,) if repository else ()),
        json.loads(revision.record_bytes),
    )

    class Database:
        def execute(self, statement, values):
            assert statement.startswith("SELECT ")
            table, column = {
                "repository_binding": ("repository_revisions", "repository_id"),
                "artifact_destination": ("artifact_destination_revisions", "destination_id"),
                "native_integration_profile": ("native_profile_revisions", "profile_id"),
            }[kind]
            assert f"FROM aep.{table} " in statement
            assert "native_profile_heads" not in statement and "disablements" not in statement
            assert f"environment_id=%s AND {column}=%s AND revision=%s" in statement
            assert values == (*case["scope"], identity, revision.revision)
            events.append("read")
            return SimpleNamespace(fetchone=lambda: None if missing else row)

    @contextmanager
    def context(actual_request, project, tenant, **kwargs):
        assert actual_request is request
        assert (tenant, project) == case["scope"][:2]
        assert kwargs == {"content": True, "activity": False}
        events.append("enter")
        permissions = set(owner.PERMISSIONS)
        if deny in owner.PERMISSIONS:
            permissions.remove(deny)
        yield SimpleNamespace(
            db=Database(),
            authority=SimpleNamespace(project_permissions=permissions),
            view={
                "tenant_id": tenant,
                "principal_id": "actor",
                "project_permissions": {"application_project_id": project},
            },
        )
        events.append("exit")
        if deny == "exit":
            raise HTTPException(401)

    authority_calls = 0

    def authority(service, actual_request):
        nonlocal authority_calls
        authority_calls += 1
        assert actual_request is request
        assert (service.tenant, service.project) == case["scope"][:2]
        events.append(f"authority-{authority_calls}")
        if deny == authority_calls:
            raise HTTPException(403)

    monkeypatch.setattr(domain, "session_context", context)
    monkeypatch.setattr(owner, "current_authority", authority)
    return (
        domain,
        request,
        {
            "tenant_id": case["scope"][0],
            "application_project_id": case["scope"][1],
            "environment_id": case["scope"][2],
            "target_payload_bytes": case["raw_payload"],
            "raw_capability_selection": case["raw_selection"],
        },
        events,
    )


@pytest.mark.parametrize(
    "kind", ["native_integration_profile", "repository_binding", "artifact_destination"]
)
def test_exact_revision_read_current_checks_and_context_exit_before_return(monkeypatch, kind):
    domain, request, args, events = invocation(monkeypatch, kind=kind)
    result = owner.compile_native_review_candidate(domain, request, **args)
    events.append("returned")
    assert events == [
        "enter",
        "authority-1",
        "read",
        "authority-2",
        "authority-3",
        "exit",
        "returned",
    ]
    assert len(result.selected_declarations) == 1
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("deny", [*sorted(owner.PERMISSIONS), 1, 2, 3, "exit"])
@pytest.mark.parametrize(
    "kind", ["native_integration_profile", "repository_binding", "artifact_destination"]
)
def test_each_authority_boundary_and_exit_failure_prevents_return(monkeypatch, deny, kind):
    domain, request, args, events = invocation(monkeypatch, deny=deny, kind=kind)
    with pytest.raises(HTTPException) as error:
        owner.compile_native_review_candidate(domain, request, **args)
    assert error.value.status_code == (401 if deny == "exit" else 403)
    if deny in owner.PERMISSIONS or deny == 1:
        assert "read" not in events
    if deny == "exit":
        assert events[-2:] == ["authority-3", "exit"]


def test_missing_exact_revision_does_not_fallback_to_head(monkeypatch):
    domain, request, args, events = invocation(monkeypatch, missing=True)
    with pytest.raises(HTTPException) as error:
        owner.compile_native_review_candidate(domain, request, **args)
    assert error.value.status_code == 404
    assert events == ["enter", "authority-1", "read", "authority-2"]


def test_empty_selection_still_requires_current_authority_and_exit(monkeypatch):
    domain, request, args, events = invocation(monkeypatch)
    args["raw_capability_selection"] = selection()
    result = owner.compile_native_review_candidate(domain, request, **args)
    assert result.selected_declarations == ()
    assert events == ["enter", "authority-1", "authority-2", "exit"]


@pytest.mark.parametrize(
    "bad", ["domain", "request", "tenant", "mutable-payload", "mutable-selection"]
)
def test_unbounded_or_untyped_entry_inputs_never_read_revisions(monkeypatch, bad):
    domain, request, args, events = invocation(monkeypatch)
    if bad == "domain":
        domain = SimpleNamespace()
    elif bad == "request":
        request = SimpleNamespace()
    elif bad == "tenant":
        args["tenant_id"] = "foreign"
    elif bad == "mutable-payload":
        args["target_payload_bytes"] = bytearray(args["target_payload_bytes"])
    else:
        args["raw_capability_selection"] = bytearray(args["raw_capability_selection"])
    with pytest.raises(ValueError):
        owner.compile_native_review_candidate(domain, request, **args)
    assert not events
