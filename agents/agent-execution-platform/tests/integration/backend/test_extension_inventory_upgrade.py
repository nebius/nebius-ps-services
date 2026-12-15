"""Real quarantine and installation metadata across the registered database suffix."""

import secrets
from dataclasses import asdict, replace

import pytest
from tests.fixtures.extension_installation_http import installation_rows
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend import test_connection_upgrade as upgrade
from tests.integration.backend import test_extension_installation as installs
from tests.integration.backend import test_extension_upload as uploads
from tests.integration.test_workspace_custody_s3 import objects as objects

from ai_support.extensions.upload_types import MAX_BYTES

pytestmark = pytest.mark.local_network
database = upgrade.database


@pytest.fixture
def inventory(database, objects):
    binding, observer, _ = objects
    binding = replace(binding, namespace=binding.namespace + "/inventory-" + secrets.token_hex(8))
    config = {
        "profile": "inert-zip-v1",
        "object_store": asdict(binding),
        "max_bytes": MAX_BYTES * 2,
        "max_objects": 2,
        "max_transfers": 2,
    }
    with uploads.fixture.ProtocolFixture(
        database, extension_upload_settings={"extension_quarantine": config}
    ) as protocol:
        uploads.setup_project(protocol)
        yield protocol, binding, observer


def persisted(database, protocol):
    rows = installation_rows(
        database,
        protocol,
        "SELECT h.artifact_version, r.record FROM aep.extension_installation_heads h "
        "JOIN aep.extension_installation_revisions r USING (tenant_id, installation_id, revision) "
        "WHERE h.tenant_id=%s AND h.application_project_id=%s ORDER BY h.page_key",
        (protocol.tenant, protocol.project),
    )
    assert len(rows) == 2
    return rows


def pages(client, base, revision):
    first = client.get(base, params={"limit": 1})
    assert first.status_code == 200
    page = first.json()
    cursor = page["next_cursor"]
    assert page["scope_revision"] == revision and len(page["items"]) == 1 and cursor
    second = client.get(base, params={"limit": 1, "cursor": cursor})
    assert second.status_code == 200
    end = second.json()
    assert end["scope_revision"] == revision and end["next_cursor"] is None
    assert len(end["items"]) == 1
    return page["items"] + end["items"], cursor


@pytest.fixture
def upgraded_project(database, inventory):
    """Project creation is an explicit predecessor. No upload is present at upgrade."""
    protocol, binding, observer = inventory
    assert uploads.rows(database, protocol) == []
    assert uploads.versions(observer, binding) == []
    advance_to_current(database, 66)
    assert uploads.rows(database, protocol) == []
    assert uploads.versions(observer, binding) == []
    return protocol, database, binding, observer


def test_first_upload_after_upgrade_uses_existing_project(upgraded_project):
    uploads.check_receipt_custody_retry_and_wrong_bytes(*upgraded_project)


def test_predecessor_lifecycle_preserves_inventory_after_upgrade(database, inventory):
    protocol, binding, observer = inventory
    installs.check_install_validate_retry_list_disable_remove(protocol, database, binding, observer)
    base = protocol.base.removesuffix("/uploads")
    before = protocol.client.get(base)
    assert before.status_code == 200
    retained = uploads.versions(observer, binding)
    assert len(retained) == 1
    advance_to_current(database, 66)
    after = protocol.client.get(base)
    assert after.status_code == 200 and after.json() == before.json()
    assert uploads.versions(observer, binding) == retained


def test_unenrolled_install_refusal_preserves_upload_and_rolls_back_every_reference(
    upgraded_project,
):
    protocol, db, binding, observer = upgraded_project
    base, content = protocol.base.removesuffix("/uploads"), installs.archive()
    uploaded = uploads.send(protocol, content)
    assert uploaded.status_code == 201
    value = installs.candidate(protocol, uploaded.json(), content)
    key = secrets.token_hex(16)
    stored = uploads.versions(observer, binding)
    records = uploads.rows(db, protocol)
    assert len(records) == len(stored) == 1
    assert db.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]
    runtime = db.bindings["application"]["runtime_role"]
    # The receipt table permits INSERT. Its invoker trigger needs the
    # protected enrollment head, which the public service cannot read.
    assert db.observe(
        "SELECT has_table_privilege(%s, 'aep.idempotency_requests', 'INSERT'), "
        "has_table_privilege(%s, 'aep.domain_enrollment_head', 'SELECT'), "
        "p.prosecdef, t.tgenabled::text FROM pg_catalog.pg_trigger t "
        "JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid "
        "WHERE t.tgrelid='aep.idempotency_requests'::regclass "
        "AND t.tgname='enrollment_guard' "
        "AND t.tgfoid='aep.ordinary_source_guard()'::regprocedure",
        (runtime, runtime),
    ) == [(True, False, False, "O")]

    def check_unmodified():
        assert db.observe(
            "SELECT (SELECT count(*) FROM aep.extension_scope_heads), "
            "(SELECT count(*) FROM aep.extension_installation_heads), "
            "(SELECT count(*) FROM aep.extension_installation_revisions), "
            "(SELECT count(*) FROM aep.extension_installation_references), "
            "(SELECT count(*) FROM aep.idempotency_requests WHERE retry_key=%s), "
            "(SELECT count(*) FROM aep.extension_uploads WHERE referenced)",
            (key,),
        ) == [(0, 0, 0, 0, 0, 0)]
        assert uploads.versions(observer, binding) == stored
        assert uploads.rows(db, protocol) == records
        assert uploads.pool(db) == (1, MAX_BYTES, 0)

    check_unmodified()
    response = installs.mutate(protocol, base, value, key=key)
    assert response.status_code == 503
    assert response.json()["code"] == "dependency_unavailable"
    assert {"location", "idempotency-key-expires-at"}.isdisjoint(response.headers)
    check_unmodified()


def test_inert_inventory_survives_upgrade_without_reopening_disabled_candidate(database, inventory):
    protocol, binding, observer = inventory
    client, base = protocol.client, protocol.base.removesuffix("/uploads")
    good, _ = installs.installed(protocol, installs.archive())
    invalid, _ = installs.installed(protocol, b"not a ZIP", scope_revision=1)
    originals = uploads.versions(observer, binding)
    assert len(originals) == 2
    initial, cursor = pages(client, base, 2)
    assert initial == [record for _, record in persisted(database, protocol)]
    assert all(record["state"] == "uploaded" for record in initial)
    assert installs.mutate(protocol, good + "/disable", {"expected_revision": 1}).status_code == 202
    assert client.get(base, params={"cursor": cursor}).status_code == 400
    rejected = installs.mutate(protocol, invalid + "/validate", {"expected_revision": 1})
    assert rejected.status_code == 202
    before = persisted(database, protocol)
    records = [record for _, record in before]
    assert {version for version, _ in before} == {item["VersionId"] for item in originals}
    assert {row["state"] for row in records} == {"disabled", "validation_failed"}
    assert client.get(invalid).json()["reason_code"] == "extension_invalid_package"
    assert all(row["bundle_digest"] is None and not row["evidence_ids"] for row in records)
    for stage in ("predecessor", "current"):
        if stage == "current":
            advance_to_current(database, 66)
        listed, _ = pages(client, base, 5)
        assert listed == records
        assert client.get(base).json() == {
            "items": records,
            "scope_revision": 5,
            "next_cursor": None,
        }
        for record in records:
            detail = client.get(base + "/" + record["installation_id"])
            assert detail.status_code == 200 and detail.json() == record
        assert persisted(database, protocol) == before
        assert uploads.versions(observer, binding) == originals
        assert uploads.pool(database)[2] == 0


def test_metadata_and_denial_before_quarantine_configuration(database):
    with uploads.fixture.ProtocolFixture(database) as protocol:
        uploads.setup_project(protocol)
        base = protocol.base.removesuffix("/uploads")
        tenant = f"/v1/tenants/{protocol.tenant}/foundation"
        client = protocol.client
        authority = client.get("/v1/session").json()
        assert "tenant.tools.manage" not in authority["governance_permissions"]
        for stage in ("predecessor", "current"):
            if stage == "current":
                advance_to_current(database, 66)
            empty = client.get(base)
            assert empty.status_code == 200
            assert empty.json() == {"items": [], "scope_revision": 0, "next_cursor": None}
            scope = client.get(base + "/scope")
            assert scope.status_code == 200 and scope.json()["scope_revision"] == 0
            assert client.get(base, params={"cursor": "unverified"}).status_code == 400
            assert client.get(tenant).status_code == 403
            assert client.get(tenant + "/scope").status_code == 403
            body = uploads.archive()
            denied = uploads.send(protocol, body, path=tenant + "/uploads", session=authority)
            assert denied.status_code == 403
            unavailable = uploads.send(protocol, body)
            assert unavailable.status_code == 503
            for response in (denied, unavailable):
                assert {"location", "idempotency-key-expires-at"}.isdisjoint(response.headers)
            assert uploads.rows(database, protocol) == []
            counts = installation_rows(
                database,
                protocol,
                "SELECT (SELECT count(*) FROM aep.extension_upload_attempts), "
                "(SELECT count(*) FROM aep.extension_scope_heads), "
                "(SELECT count(*) FROM aep.extension_installation_heads), "
                "(SELECT count(*) FROM aep.extension_installation_revisions)",
            )
            assert counts == [(0, 0, 0, 0)]
