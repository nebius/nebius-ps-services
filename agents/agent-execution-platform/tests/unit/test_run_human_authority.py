"""Boundary refusals only; positive current authority requires the real SQL fixture."""

import copy
import pickle
from types import SimpleNamespace

import pytest
from fastapi import Request
from fastapi.routing import APIRoute

from ai_support.runs.human_authority import (
    CurrentRunHumanEvidence,
    RunHumanAuthorityError,
    _request_target,
    run_human_context,
)

TEMPLATE = "/v1/tenants/{tenant_id}/projects/{application_project_id}/runs"
TARGET = "/v1/tenants/tenant/projects/project/runs"


def request():
    async def endpoint():
        pass

    route = APIRoute(TEMPLATE, endpoint, methods=["POST"], operation_id="create_project_run")
    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "path": TARGET,
            "raw_path": TARGET.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": [(b"origin", b"https://example.invalid"), (b"x-csrf-token", b"csrf")],
            "path_params": {"tenant_id": "tenant", "application_project_id": "project"},
            "route": route,
            "endpoint": endpoint,
        }
    )


def test_closed_exact_target():
    assert _request_target(request(), "tenant", "project") == TARGET


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("method", "GET"),
        ("scheme", "http"),
        ("path", TARGET + "/"),
        ("raw_path", TARGET.replace("tenant/", "%74enant/").encode()),
        ("raw_path", TARGET.encode() + b"?x=1"),
        ("query_string", b"tenant_id=foreign"),
        ("root_path", "/prefix"),
        ("path_params", {"tenant_id": "foreign", "application_project_id": "project"}),
        ("path_params", {"tenant_id": "tenant", "application_project_id": "project", "id": "x"}),
        ("route", SimpleNamespace(operation_id="create_project_run", path=TEMPLATE)),
        ("endpoint", lambda: None),
    ],
)
def test_ambiguous_target_refused(key, value):
    incoming = request()
    incoming.scope[key] = value
    with pytest.raises(RunHumanAuthorityError):
        _request_target(incoming, "tenant", "project")


@pytest.mark.parametrize("identity", ["", "x/y", "%74enant", "a" * 129, None, 1])
def test_noncanonical_scope_refused(identity):
    with pytest.raises(RunHumanAuthorityError):
        _request_target(request(), identity, "project")


def test_wrong_actual_operation_refused():
    incoming = request()
    incoming.scope["route"].operation_id = "create_case"
    with pytest.raises(RunHumanAuthorityError):
        _request_target(incoming, "tenant", "project")


def test_caller_cannot_supply_authority_or_callbacks():
    with (
        pytest.raises(RunHumanAuthorityError),
        run_human_context(
            SimpleNamespace(),
            request(),
            tenant_id="tenant",
            application_project_id="project",
            origin="https://example.invalid",
        ),
    ):
        pytest.fail("fabricated Domain accepted")
    with (
        pytest.raises(TypeError),
        run_human_context(
            None,
            request(),
            tenant_id="tenant",
            application_project_id="project",
            origin="https://example.invalid",
            clock=lambda: 0,
        ),
    ):
        pytest.fail("replacement clock accepted")


def test_forged_evidence_is_inert_and_nonserializable():
    with pytest.raises(RunHumanAuthorityError):
        CurrentRunHumanEvidence()
    forged = object.__new__(CurrentRunHumanEvidence)
    assert repr(forged) == "CurrentRunHumanEvidence()"
    for name in ("connection", "reference", "reference_bytes", "lease_bytes"):
        with pytest.raises(RunHumanAuthorityError):
            getattr(forged, name)
    with pytest.raises(RunHumanAuthorityError):
        forged.recheck()
    for operation in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(RunHumanAuthorityError):
            operation(forged)
