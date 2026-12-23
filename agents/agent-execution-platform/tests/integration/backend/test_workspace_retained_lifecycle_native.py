"""Real upload/scan/specification producers followed by retained suspension.

Issuer/bootstrap, versioned bucket and source-bound scanner are fixture setup.
All content and lifecycle transitions use product HTTPS routes. SQL and passive
provider tracing only observe postconditions; no custody facts are injected.
"""

import json
import os
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.integration.backend.test_agent_drafts import database as database
from tests.integration.backend.test_model_connection_drafts import grant
from tests.integration.backend.test_workspace_lifecycle import command, suspend
from tests.integration.backend.test_workspace_specification_readiness import (
    accept,
    pair,
    propose,
    review_command,
    target,
)
from tests.integration.backend.test_workspace_upload_native import native as native
from tests.integration.backend.test_workspace_upload_native import send_file, versions
from tests.integration.backend.test_workspace_upload_storage import (
    aged_collector_clock,
    controlled_upload_http,
    manifest,
    upload_value,
)
from tests.integration.test_workspace_custody_s3 import objects as objects

from ai_support.cloud_workspaces.custody import S3Custody
from ai_support.cloud_workspaces.lifecycle_migration import CHILDREN
from ai_support.cloud_workspaces.scanner import LocalScanner, ScannerBinding

pytestmark = [
    pytest.mark.local_network,
    pytest.mark.slow,
    pytest.mark.skipif(
        not os.environ.get("AEP_UPLOAD_SCANNER_BINDING"),
        reason="explicit protected source-bound scanner binding required",
    ),
]


def management(protocol):
    grant(protocol, "tenant-administrator")
    session = protocol.client.get("/v1/session").json()
    role = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/access/roles",
        json={
            "name": "Retained workspace lifecycle trial",
            "scope": "project",
            "permissions": ["project.workspaces.manage"],
        },
        headers=protocol.headers(session),
    )
    assert role.status_code == 200
    grant(protocol, role.json()["role_id"], protocol.project)
    protocol.session = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()


def children(protocol):
    return {
        table: protocol.database.observe(
            f"SELECT row_to_json(r) FROM aep.{table} r WHERE tenant_id=%s "
            "AND application_project_id=%s AND cloud_workspace_id=%s "
            "ORDER BY row_to_json(r)::text",
            (protocol.tenant, protocol.project, protocol.workspace),
        )
        for table in CHILDREN
    }


def test_actual_accepted_specification_and_unreferenced_original_survive_suspension(
    native, record_property
):
    protocol, binding, observer = native
    for name, value in {
        "database_owner": protocol.database.owner,
        "database_container": protocol.database.container_id,
        "database_volumes": json.dumps(protocol.database.volume_ids),
        "database_directory": str(protocol.database.directory),
        "api_pid": protocol.server.pid,
        "trace_directory": str(protocol.trace.directory),
    }.items():
        record_property(name, value)
    management(protocol)
    fixture, contents = pair()
    documents = [send_file(protocol, content) for content in contents]
    unused = send_file(protocol, b"Retained unreferenced original.\n")
    published = protocol.client.post(
        protocol.upload_base + "/revisions",
        json={"expected_head_revision_id": None, "manifest": manifest(*documents)},
        headers=protocol.headers(protocol.session),
    )
    assert published.status_code == 201, published.status_code
    protocol.specifications = protocol.upload_base + "/specifications"
    protocol.proposal = {
        "source_revision_id": published.json()["revision_id"],
        "requirements_artifact_id": documents[0]["ready_artifact"]["artifact_id"],
        "design_artifact_id": documents[1]["ready_artifact"]["artifact_id"],
        "acceptance_ids": fixture["acceptance_ids"],
    }
    candidate = propose(protocol)
    base = target(protocol, candidate)
    preview = protocol.client.get(
        base + "/readiness-preview",
        params={"expected_revision": candidate["revision"], "digest": candidate["digest"]},
    )
    assert preview.status_code == 200
    assessment = protocol.client.post(
        base + "/readiness-assessment",
        json=review_command(preview.json()),
        headers=protocol.headers(protocol.session),
    )
    assert assessment.status_code == 201 and assessment.json()["blocking_codes"] == []
    assert accept(protocol, candidate, assessment.json()).status_code == 201
    workspace = protocol.client.get(protocol.upload_base).json()
    assert workspace["head_revision_id"] and workspace["accepted_specification_head"]
    before = children(protocol)
    original_versions = versions(observer, binding)
    assert len(original_versions) == 3
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.workspace_upload_attempts WHERE tenant_id=%s "
        "AND (state<>'released' OR NOT worker_quiescent OR NOT spool_cleaned)",
        (protocol.tenant,),
    ) == [(0,)]
    start = protocol.trace.barrier(observer)
    assert (
        suspend(
            protocol, workspace, value=command(workspace, expected_head_revision_id=None)
        ).status_code
        == 409
    )
    headers = protocol.headers(protocol.session)
    response = suspend(protocol, workspace, headers=headers)
    assert response.status_code == 202, response.status_code
    assert response.json()["state"] == "succeeded"
    assert suspend(protocol, workspace, headers=headers).json() == response.json()
    assert protocol.client.get(response.headers["Location"]).json() == response.json()
    assert protocol.client.get(protocol.upload_base).json() == {
        **workspace,
        "state": "suspended",
        "lifecycle_revision": 1,
    }
    for suffix in ("members", "capability-selection"):
        assert protocol.client.get(protocol.upload_base + "/" + suffix).status_code == 200
    for suffix in ("files", "specifications", "files/" + documents[0]["file_id"] + "/content"):
        assert protocol.client.get(protocol.upload_base + "/" + suffix).status_code == 409
    end = protocol.trace.barrier(observer)
    protocol.trace.assert_no_mutations(start, end)
    assert children(protocol) == before
    assert versions(observer, binding) == original_versions
    assert protocol.database.observe(
        "SELECT committed,charge_state,gc_state FROM aep.workspace_uploads "
        "WHERE tenant_id=%s AND upload_id=%s",
        (protocol.tenant, unused["upload_id"]),
    ) == [(False, "reserved", "retained")]
    for table in ("workspace_suspensions", "access_audit", "access_outbox"):
        condition = (
            ""
            if table == "workspace_suspensions"
            else " AND record->>'operation'='change_workspace_lifecycle'"
        )
        assert protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s" + condition,
            (protocol.tenant,),
        ) == [(1,)]
    record_property("retained_originals", 3)
    record_property("accepted_specification_heads", 1)
    record_property("unchanged_child_tables", len(CHILDREN))


@pytest.mark.parametrize("put_original", [False, True])
def test_actual_collection_then_settled_original_allows_suspension(
    native, monkeypatch, record_property, put_original
):
    """Only collector eligibility uses a +3h fixture clock, not elapsed-time proof."""
    original, binding, observer = native
    management(original)
    record_property("database_container", original.database.container_id)
    record_property("database_volumes", json.dumps(original.database.volume_ids))
    record_property("database_directory", str(original.database.directory))
    record_property("api_pid", original.server.pid)
    record_property("trace_directory", str(original.trace.directory))
    record_property("retention_age_fixture", "scoped_collector_clock_plus_three_hours")
    with ExitStack() as cleanup:
        scanner = LocalScanner(
            ScannerBinding.from_mapping(
                json.loads(Path(os.environ["AEP_UPLOAD_SCANNER_BINDING"]).read_text())
            )
        )
        cleanup.callback(scanner.close)
        storage = S3Custody(binding)
        cleanup.callback(storage.close)
        client, origin = cleanup.enter_context(
            controlled_upload_http(original, monkeypatch, storage, scanner)
        )
        protocol = SimpleNamespace(
            client=client,
            database=original.database,
            tenant=original.tenant,
            project=original.project,
            workspace=original.workspace,
            base=original.base,
            upload_base=original.upload_base,
            session=original.session,
            trace=original.trace,
            headers=lambda session: {**original.headers(session), "Origin": origin},
        )
        content = b"Original for exact collection.\n"
        admitted = client.post(
            protocol.upload_base + "/uploads",
            json=upload_value(content),
            headers=protocol.headers(protocol.session),
        )
        assert admitted.status_code == 201
        if put_original:
            response = client.put(
                admitted.headers["Location"] + "/content",
                content=content,
                headers={
                    **protocol.headers(protocol.session),
                    "Content-Type": "application/octet-stream",
                },
            )
            assert response.status_code == 201 and response.json()["state"] == "uploaded"
        saved = client.get(protocol.upload_base).json()
        assert suspend(protocol, saved).status_code == 409
        old_versions = versions(observer, binding)
        assert len(old_versions) == int(put_original)
        scope = protocol.tenant, protocol.project, protocol.workspace
        with aged_collector_clock(monkeypatch, scope):
            retained = send_file(protocol, b"Completed retained original.\n")
        assert protocol.database.observe(
            "SELECT gc_state,charge_state FROM aep.workspace_uploads WHERE upload_id=%s",
            (admitted.json()["upload_id"],),
        ) == [("deleted", "released")]
        remaining = versions(observer, binding)
        assert len(remaining) == 1 and not (set(old_versions) & set(remaining))
        before = children(protocol)
        start = protocol.trace.barrier(observer)
        response = suspend(protocol, saved)
        assert response.status_code == 202
        assert client.get(protocol.upload_base).json() == {
            **saved,
            "state": "suspended",
            "lifecycle_revision": 1,
        }
        end = protocol.trace.barrier(observer)
        protocol.trace.assert_no_mutations(start, end)
        assert children(protocol) == before
        assert versions(observer, binding) == remaining
        assert protocol.database.observe(
            "SELECT gc_state,charge_state FROM aep.workspace_uploads WHERE upload_id=%s",
            (retained["upload_id"],),
        ) == [("retained", "reserved")]
