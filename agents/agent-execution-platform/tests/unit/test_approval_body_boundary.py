"""Approval ingress must finish bounded input before borrowing mutation authority.

Real Request streaming, schema validation and route entrypoints; database and
credential custody are isolated. This is not a PostgreSQL or login trial.
"""

import asyncio
import json
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from ai_support import api


@pytest.fixture
def boundary(monkeypatch, tmp_path):
    observed = SimpleNamespace(entered=0, commands=0, allow=True, active=False)
    monkeypatch.setattr(api, "DomainPool", lambda *_: None)
    monkeypatch.setattr(api, "KubernetesCredentialResolver", lambda *_: None)
    recovery = tmp_path / "recovery.json"
    recovery.write_text('{"recovery_generation":"fixture-generation"}')
    recovery.chmod(0o600)

    @contextmanager
    def session(_self, _request, *, resource):
        assert resource == ("approval", "proposal-one")
        observed.entered += 1
        if not observed.allow:
            raise HTTPException(403)
        observed.active = True
        try:
            yield None, {}, None
        finally:
            observed.active = False

    def admit(_self, _db, _session, _request, _id, _value, _origin):
        assert observed.active
        observed.commands += 1
        return 202, {"state": "received"}, "/v1/commands/one", datetime.now(UTC)

    monkeypatch.setattr(api.Domain, "session", session)
    monkeypatch.setattr(api.TaskPermissions, "admit", admit)
    app = api.create_app(
        {
            "deployment_id": "fixture-release",
            "public_origin": "https://example.invalid",
            "contracts_dir": str(Path(__file__).resolve().parents[2] / "docs/contracts"),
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
    return observed, endpoints


def request(receive, decision):
    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "path": f"/v1/approvals/proposal-one/{decision}",
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
            "server": ("example.invalid", 443),
        },
        receive,
    )


@pytest.mark.parametrize("decision", ["approve", "deny"])
@pytest.mark.parametrize("revoked", [False, True])
def test_waiting_body_borrows_no_authority_and_checks_current_access(boundary, decision, revoked):
    observed, endpoints = boundary

    async def trial():
        waiting, release = asyncio.Event(), asyncio.Event()

        async def receive():
            waiting.set()
            await release.wait()
            return {
                "type": "http.request",
                "body": json.dumps(
                    {
                        "proposal_digest": "a" * 64,
                        "decision": decision,
                        "expected_version": 1,
                    }
                ).encode(),
            }

        task = asyncio.create_task(
            endpoints[decision + "_proposal"](request(receive, decision), "proposal-one")
        )
        try:
            await asyncio.wait_for(waiting.wait(), 1)
            assert observed.entered == observed.commands == 0
            observed.allow = not revoked
            release.set()
            if revoked:
                with pytest.raises(HTTPException) as error:
                    await task
                assert error.value.status_code == 403
                assert observed.commands == 0
            else:
                assert (await task).status_code == 202
                assert observed.commands == 1
            assert observed.entered == 1
            assert not observed.active
        finally:
            release.set()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(trial())


@pytest.mark.parametrize("decision", ["approve", "deny"])
@pytest.mark.parametrize(
    "failure,status",
    [
        ("timeout", 400),
        ("disconnect", 400),
        ("malformed", 400),
        ("oversize", 413),
        ("schema", 422),
        ("cancel", None),
    ],
)
def test_bad_body_never_borrows_authority(boundary, monkeypatch, decision, failure, status):
    observed, endpoints = boundary
    monkeypatch.setattr(api, "BODY_TIMEOUT_SECONDS", 0.02)

    async def receive():
        if failure == "timeout":
            await asyncio.Event().wait()
        if failure == "cancel":
            raise asyncio.CancelledError
        if failure == "disconnect":
            return {"type": "http.disconnect"}
        return {
            "type": "http.request",
            "body": {
                "malformed": b"{",
                "oversize": b"x" * (1024 * 1024 + 1),
                "schema": b"{}",
            }[failure],
        }

    async def trial():
        with pytest.raises(
            asyncio.CancelledError if failure == "cancel" else HTTPException
        ) as error:
            await endpoints[decision + "_proposal"](request(receive, decision), "proposal-one")
        if status is not None:
            assert error.value.status_code == status
        assert observed.entered == observed.commands == 0

    asyncio.run(trial())
