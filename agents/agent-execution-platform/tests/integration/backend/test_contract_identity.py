"""Current release identity is a precondition, never mutation authority."""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.local_network
FIXTURE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "foundation.py"
spec = importlib.util.spec_from_file_location("contract_identity_fixture", FIXTURE_PATH)
assert spec is not None and spec.loader is not None
fixture_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture_module)


@pytest.fixture(scope="module")
def database():
    with fixture_module.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database):
    with fixture_module.ProtocolFixture(database) as result:
        response, _ = result.login()
        assert response.status_code == 303
        yield result


def snapshot(protocol):
    tables = (
        "sessions",
        "access_projects",
        "project_provisioning_receipts",
        "groups",
        "group_memberships",
        "role_assignments",
        "idempotency_requests",
        "model_connections",
    )
    return {
        table: protocol.database.observe(
            "SELECT row_to_json(t) FROM aep."
            + table
            + " t WHERE tenant_id=%s ORDER BY row_to_json(t)::text",
            (protocol.tenant,),
        )
        for table in tables
    }


@pytest.mark.parametrize(
    "identity,status,code",
    [
        (None, 422, "invalid_input"),
        ("", 422, "invalid_input"),
        ("a" * 63, 422, "invalid_input"),
        ("A" * 64, 422, "invalid_input"),
        ("g" * 64, 422, "invalid_input"),
        ("0" * 64, 409, "contract_mismatch"),
    ],
)
def test_logout_identity_rejection_has_no_server_effect(protocol, identity, status, code):
    session = protocol.client.get("/v1/session").json()
    headers = protocol.headers(session)
    headers.pop("Idempotency-Key")
    headers.pop("X-AEP-Contract-Identity")
    if identity is not None:
        headers["X-AEP-Contract-Identity"] = identity
    before = snapshot(protocol)
    cookies = dict(protocol.client.cookies)
    response = protocol.client.post("/auth/logout", headers=headers)
    assert response.status_code == status
    assert response.json()["code"] == code
    assert response.json()["status"] == status
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["cache-control"] == "no-store"
    assert not response.headers.get_list("set-cookie")
    assert snapshot(protocol) == before
    assert dict(protocol.client.cookies) == cookies
    assert protocol.client.get("/v1/session").status_code == 200
    # Fresh bootstrap supplies authority only for this explicit subsequent action.
    valid = protocol.headers(session)
    valid.pop("Idempotency-Key")
    response = protocol.client.post("/auth/logout", headers=valid)
    assert response.status_code == 303
    assert response.headers.get_list("set-cookie")
    assert protocol.client.get("/v1/session").status_code == 401


@pytest.mark.parametrize("case,status", [("unauthenticated", 401), ("origin", 403), ("csrf", 403)])
def test_logout_security_precedes_identity(protocol, case, status):
    session = protocol.client.get("/v1/session").json()
    headers = protocol.headers(session)
    headers.pop("X-AEP-Contract-Identity")
    if case == "unauthenticated":
        protocol.client.cookies.clear()
    elif case == "origin":
        headers["Origin"] = "https://foreign.example.invalid"
    else:
        headers.pop("X-CSRF-Token")
    before = snapshot(protocol)
    response = protocol.client.post("/auth/logout", headers=headers)
    assert response.status_code == status
    assert not response.headers.get_list("set-cookie")
    assert snapshot(protocol) == before


@pytest.mark.parametrize(
    "identity,status,code", [(None, 422, "invalid_input"), ("0" * 64, 409, "contract_mismatch")]
)
def test_mutation_identity_rejection_and_current_authorization(protocol, identity, status, code):
    session = protocol.client.get("/v1/session").json()
    headers = protocol.headers(session)
    headers.pop("X-AEP-Contract-Identity")
    if identity is not None:
        headers["X-AEP-Contract-Identity"] = identity
    path = "/v1/tenants/" + protocol.tenant + "/projects"
    before = snapshot(protocol)
    response = protocol.client.post(path, headers=headers, json={"display_name": "Rejected"})
    assert response.status_code == status
    assert response.json()["code"] == code
    assert snapshot(protocol) == before
    foreign = path.replace(protocol.tenant, protocol.other_tenant)
    assert (
        protocol.client.post(
            foreign, headers=headers, json={"display_name": "Rejected"}
        ).status_code
        == 404
    )
    # Fixture removes authority before a separate denial trial.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        db.execute("DELETE FROM aep.role_assignments WHERE tenant_id=%s", (protocol.tenant,))
    before = snapshot(protocol)
    response = protocol.client.post(path, headers=headers, json={"display_name": "Rejected"})
    assert response.status_code == 403
    assert snapshot(protocol) == before


def test_duplicate_identity_is_malformed(protocol):
    session = protocol.client.get("/v1/session").json()
    headers = list(protocol.headers(session).items())
    headers.append(("X-AEP-Contract-Identity", "0" * 64))
    before = snapshot(protocol)
    response = protocol.client.post("/auth/logout", headers=headers)
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_input"
    assert snapshot(protocol) == before
