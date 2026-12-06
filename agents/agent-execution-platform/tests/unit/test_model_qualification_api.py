"""Public startup composition only; no provider or protected-control execution."""

import asyncio
import threading
from pathlib import Path

import pytest
from pydantic import ValidationError
from tests.fixtures.lifecycle_identity import Issuer
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material

from ai_support import api
from ai_support.model_configurations.qualification_relay import (
    QualificationRelay,
    QualificationRelayError,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def startup(monkeypatch, tmp_path):
    observed = {"runtime_pool": 0}

    def pool(*_args):
        observed["runtime_pool"] += 1
        return None

    monkeypatch.setattr(api, "DomainPool", pool)
    monkeypatch.setattr(api, "KubernetesCredentialResolver", lambda *_: None)
    monkeypatch.setattr(
        api,
        "install_model_configuration_routes",
        lambda _app, _domain, _approvals, **kwargs: observed.update(kwargs),
    )
    recovery = tmp_path / "recovery.json"
    recovery.write_text('{"recovery_generation":"fixture-generation"}')
    recovery.chmod(0o600)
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
    issuer = Issuer(tmp_path)
    cert, key, _, _ = issuer.issue()
    relay = {
        "origin": "https://localhost",
        "certificate_file": str(cert),
        "key_file": str(key),
        "ca_file": str(issuer.path),
    }
    return settings, relay, observed


def test_startup_constructs_real_client_and_passes_only_relay(startup):
    settings, relay, observed = startup
    app = api.create_app(
        settings | {"model_qualification_relay": relay}, cancel_event=threading.Event()
    )
    assert type(observed["qualification_relay"]) is QualificationRelay
    assert observed["runtime_pool"] == 1
    assert all(not route.path.startswith("/internal/") for route in app.routes)
    assert "database_url" not in relay and "migration_role" not in relay


def test_unconfigured_probe_has_no_transport_owner(startup):
    settings, _, observed = startup
    api.create_app(settings, cancel_event=threading.Event())
    assert observed["qualification_relay"] is None


@pytest.mark.parametrize("change", ["missing_key", "extra_database", "nontext_origin"])
def test_invalid_relay_settings_rejected_before_runtime_pool(startup, change):
    settings, relay, observed = startup
    if change == "missing_key":
        relay.pop("key_file")
    elif change == "extra_database":
        relay["database_url"] = "not-a-credential"
    else:
        relay["origin"] = 1
    with pytest.raises(ValidationError):
        api.create_app(
            settings | {"model_qualification_relay": relay}, cancel_event=threading.Event()
        )
    assert observed["runtime_pool"] == 0


def test_unsafe_client_key_refuses_startup_before_pool(startup):
    settings, relay, observed = startup
    Path(relay["key_file"]).chmod(0o644)
    with pytest.raises(QualificationRelayError):
        api.create_app(
            settings | {"model_qualification_relay": relay}, cancel_event=threading.Event()
        )
    assert observed["runtime_pool"] == 0


def test_relay_configuration_never_admits_control_database(startup):
    settings, relay, observed = startup
    settings["database_urls"]["control_db"] = "not-a-credential"
    with pytest.raises(ValueError, match="only its application-domain runtime credential"):
        api.create_app(
            settings | {"model_qualification_relay": relay}, cancel_event=threading.Event()
        )
    assert observed["runtime_pool"] == 0


@pytest.mark.parametrize("stage", ["before-entry", "during-open"])
def test_lifespan_cancellation_refuses_serving_and_preserves_cleanup(startup, monkeypatch, stage):
    settings, _, _ = startup
    cancel_event, calls = threading.Event(), []

    class Pool:
        def open(self):
            calls.append("pool-open")
            if stage == "during-open":
                cancel_event.set()

        def close(self):
            assert cancel_event.is_set()
            calls.append("pool-close")

    class Credentials:
        async def close(self):
            calls.append("credentials-close")

    real_authentication, real_issuer = api.Authentication, api.IssuerHTTP

    def authentication(*args):
        result = real_authentication(*args)
        original = result.jwks_cache.close

        async def close():
            calls.append("jwks-close")
            await original()

        monkeypatch.setattr(result.jwks_cache, "close", close)
        return result

    def issuer(*args):
        result = real_issuer(*args)
        original = result.close

        def close():
            calls.append("issuer-close")
            return original()

        monkeypatch.setattr(result, "close", close)
        return result

    monkeypatch.setattr(api, "DomainPool", lambda *_: Pool())
    monkeypatch.setattr(api, "KubernetesCredentialResolver", lambda *_: Credentials())
    monkeypatch.setattr(api, "Authentication", authentication)
    monkeypatch.setattr(api, "IssuerHTTP", issuer)
    app = api.create_app(settings, cancel_event=cancel_event)
    if stage == "before-entry":
        cancel_event.set()

    async def exercise():
        with pytest.raises(RuntimeError, match="^verification_cancelled$"):
            async with app.router.lifespan_context(app):
                calls.append("served")

    asyncio.run(exercise())
    assert calls == (["pool-open"] if stage == "during-open" else []) + [
        "jwks-close",
        "credentials-close",
        "issuer-close",
        "pool-close",
    ]
