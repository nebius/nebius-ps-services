"""Runtime-role SQL boundaries; identity is declared component fixture setup."""

import secrets
from contextlib import contextmanager

import psycopg
import pytest
from psycopg.types.json import Jsonb
from starlette.requests import Request
from tests.integration.backend.test_extension_installation import candidate, mutate
from tests.integration.backend.test_extension_upload import native as native
from tests.integration.backend.test_extension_upload import objects as objects
from tests.integration.backend.test_extension_upload import send
from tests.unit.test_extension_package_validation import archive

from ai_support.contracts import ContractRegistry
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import Domain
from ai_support.extensions.installation_store import InstallationStore
from ai_support.extensions.upload_runtime import configure

pytestmark = pytest.mark.local_network


@pytest.mark.parametrize("state", ["absent", None, 7, "validated", "validating"])
def test_runtime_cannot_publish_missing_state_or_unobserved_transition(native, state):
    protocol, database, _, _ = native
    content = archive()
    receipt = send(protocol, content)
    assert receipt.status_code == 201
    installed = mutate(
        protocol,
        protocol.base.removesuffix("/uploads"),
        candidate(protocol, receipt.json(), content),
    )
    assert installed.status_code == 201
    record = installed.json()
    record.update(revision=2, scope_revision=2, state=state)
    if state == "absent":
        del record["state"]
    scope = (protocol.tenant, protocol.project)
    with (
        pytest.raises(psycopg.errors.RaiseException),
        database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=scope[0],
            principal_id=protocol.session["principal_id"],
            application_project_id=scope[1],
        ),
    ):
        db.execute(
            "INSERT INTO aep.extension_installation_revisions VALUES (%s,%s,%s,2,%s)",
            (*scope, record["installation_id"], Jsonb(record)),
        )
        db.execute(
            "UPDATE aep.extension_scope_heads SET revision=2 WHERE tenant_id=%s", (scope[0],)
        )
        db.execute(
            "UPDATE aep.extension_installation_heads SET revision=2 WHERE tenant_id=%s", (scope[0],)
        )
    current = protocol.client.get(
        protocol.base.removesuffix("/uploads") + "/" + record["installation_id"]
    )
    assert (
        current.status_code == 200
        and current.json()["state"] == "uploaded"
        and current.json()["revision"] == 1
    )


def test_runtime_reference_flag_is_derived_and_orphan_revision_rolls_back(native):
    protocol, database, _, _ = native
    content = archive()
    receipt = send(protocol, content)
    installed = mutate(
        protocol,
        protocol.base.removesuffix("/uploads"),
        candidate(protocol, receipt.json(), content),
    )
    assert installed.status_code == 201
    scope = (protocol.tenant, protocol.project)
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=scope[0],
            principal_id=protocol.session["principal_id"],
            application_project_id=scope[1],
        ),
    ):
        db.execute("UPDATE aep.extension_uploads SET referenced=false")
    record = installed.json() | {"revision": 2, "scope_revision": 2, "state": "disabled"}
    with (
        pytest.raises(psycopg.errors.RaiseException),
        database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=scope[0],
            principal_id=protocol.session["principal_id"],
            application_project_id=scope[1],
        ),
    ):
        db.execute(
            "INSERT INTO aep.extension_installation_revisions VALUES (%s,%s,%s,2,%s)",
            (*scope, record["installation_id"], Jsonb(record)),
        )


def test_runtime_validation_claim_and_revision_are_atomic(native):
    protocol, database, _, _ = native
    content = archive()
    receipt = send(protocol, content)
    assert receipt.status_code == 201
    base = protocol.base.removesuffix("/uploads")
    installed = mutate(protocol, base, candidate(protocol, receipt.json(), content))
    assert installed.status_code == 201, installed.text
    installation_id = installed.json()["installation_id"]
    scope = (protocol.tenant, protocol.project)
    domain = Domain(None, ContractRegistry(), b"fixture" * 8, {}, "fixture")
    uploads = configure(protocol.config, domain, "https://example.invalid")
    store = InstallationStore(domain, "https://example.invalid", uploads.store.configuration)
    request = Request(
        {
            "type": "http",
            "scheme": "https",
            "server": ("example.invalid", 443),
            "path": base + "/" + installation_id + "/validate",
            "query_string": b"",
            "headers": [],
        }
    )

    @contextmanager
    def authority(_request, _scope, _action):
        with (
            database.connect(runtime=True) as db,
            tenant_transaction(
                db,
                tenant_id=scope[0],
                principal_id=protocol.session["principal_id"],
                application_project_id=scope[1],
            ),
        ):
            db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (scope[0],)
            )
            yield db, protocol.session, secrets.token_hex(16)

    store.authorized = authority
    try:
        result, work = store.admit_validation(
            request, scope, installation_id, {"expected_revision": 1}, secrets.token_hex(16)
        )
        assert result[0] == 202 and result[1]["state"] == "validating"
        assert work["revision"] == 2
        with (
            database.connect(runtime=True) as db,
            tenant_transaction(
                db,
                tenant_id=scope[0],
                principal_id=protocol.session["principal_id"],
                application_project_id=scope[1],
            ),
        ):
            assert db.execute(
                "SELECT revision FROM aep.extension_installation_heads"
            ).fetchall() == [(2,)]
            assert db.execute(
                "SELECT revision FROM aep.extension_validation_claims"
            ).fetchall() == [(2,)]
    finally:
        assert uploads.close()
