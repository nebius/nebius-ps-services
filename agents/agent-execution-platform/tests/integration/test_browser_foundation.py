"""Actual TLS/API fixture preconditions; separate Playwright gate proves browser login."""

import json
import os

import pytest
from tests.fixtures.browser_foundation import BrowserFoundation
from tests.fixtures.duty_policy import DutyDatabase

pytestmark = pytest.mark.local_network


def test_real_browser_fixture_preconditions_static_api_and_cleanup():
    root = os.environ.get("AEP_BROWSER_FRONTEND_ROOT")
    manifest = os.environ.get("AEP_BROWSER_FRONTEND_MANIFEST")
    if not root or not manifest:
        pytest.skip("Requires an explicitly frozen browser frontend build")
    owner = None
    with DutyDatabase() as database:
        with BrowserFoundation(database, frontend_root=root, frontend_manifest=manifest) as owner:
            descriptor = owner.public_descriptor()
            assert set(descriptor) == {
                "trial_id",
                "application_origin",
                "browser_login_url",
                "tenant_id",
                "provider_id",
                "frontend_digest",
            }
            assert owner.observe_preconditions() == dict.fromkeys(
                (
                    "sessions",
                    "oidc_transactions",
                    "access_projects",
                    "project_provisioning_receipts",
                    "idempotency_requests",
                ),
                0,
            )
            assert owner.observe_login()["fixed_principal_sessions"] == 0
            response = owner.client.get("/")
            assert response.status_code == 200 and "text/html" in response.headers["content-type"]
            assert owner.client.get("/v1/session").status_code == 401
            # The real product catch-all authenticates before unavailable-route
            # handling; the outer dispatcher must preserve this 401 unchanged.
            api_error = owner.client.get("/v1/unknown")
            assert api_error.status_code == 401
            assert api_error.headers["content-type"].startswith("application/problem+json")
            assert owner.client.get("/unknown").status_code == 404
            origins = json.loads((owner.directory / "product-module-origins.json").read_text())
            assert origins["mode"] == "source" and "ai_support.api" in origins["modules"]
            pid = owner.server.pid
            directory = owner.directory
        assert owner.close()["directory_absent"] and not directory.exists()
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
        assert database.container_id is not None
    assert database.container_id is None and not database.volume_ids and database.temporary is None


def test_startup_failure_closes_partial_listener_and_directory(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from tests.fixtures import browser_foundation as fixture
    from tests.unit.test_browser_foundation import build

    root, manifest = build(tmp_path)
    owner = fixture.BrowserFoundation(
        SimpleNamespace(directory=tmp_path), frontend_root=root, frontend_manifest=manifest
    )
    import socket

    listener = socket.socket()

    def fail():
        owner.listener = listener
        raise RuntimeError("synthetic_startup_failure")

    monkeypatch.setattr(owner, "_start", fail)
    with pytest.raises(RuntimeError, match="synthetic_startup_failure"):
        owner.start()
    assert listener.fileno() == -1 and not owner.directory.exists()
    assert owner.close()["directory_absent"]
