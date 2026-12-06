"""Actual upload → committed manifest → draft proposal → list.

Fixture issuer/bootstrap, versioned bucket and scanner bindings are setup.
Every admission, byte transfer, scan, publication and proposal uses HTTPS product
routes. Read-only SQL and passive S3 trace independently observe postconditions.
The missing-source request is the retained negative control before publication.
"""

import hashlib
import json
import os

import pytest
from tests.integration.backend.test_agent_drafts import database as database
from tests.integration.backend.test_workspace_specifications import counts, expected_pins, post
from tests.integration.backend.test_workspace_upload_native import native as native
from tests.integration.backend.test_workspace_upload_native import send_file, versions
from tests.integration.backend.test_workspace_upload_storage import manifest
from tests.integration.test_workspace_custody_s3 import objects as objects

from ai_support.contracts import canonical_json

pytestmark = [
    pytest.mark.local_network,
    pytest.mark.slow,
    pytest.mark.skipif(
        not os.environ.get("AEP_UPLOAD_SCANNER_BINDING"),
        reason="explicit protected source-bound scanner binding required",
    ),
]


def test_actual_committed_uploads_propose_and_list_without_promotion(native, record_property):
    protocol, binding, observer = native
    record_property("database_owner", protocol.database.owner)
    record_property("database_container", protocol.database.container_id)
    record_property("database_volumes", json.dumps(protocol.database.volume_ids))
    record_property("database_directory", str(protocol.database.directory))
    record_property("api_pid", protocol.server.pid)
    record_property("trace_owner", protocol.trace.owner)
    record_property("trace_directory", str(protocol.trace.directory))
    documents = [
        send_file(protocol, b"Requirements: preserve evidence.\n"),
        send_file(protocol, b"Design: immutable source pins.\n"),
    ]
    protocol.documents = documents
    protocol.specifications = protocol.upload_base + "/specifications"
    protocol.proposal = {
        "source_revision_id": "unpublished-source",
        "requirements_artifact_id": documents[0]["ready_artifact"]["artifact_id"],
        "design_artifact_id": documents[1]["ready_artifact"]["artifact_id"],
        "acceptance_ids": ["AC-2", "AC-1"],
    }
    assert post(protocol).status_code == 404
    assert counts(protocol) == [0, 0, 0, 0]
    original_versions = versions(observer, binding)
    assert len(original_versions) == 2
    start = protocol.trace.barrier(observer)
    published = protocol.client.post(
        protocol.upload_base + "/revisions",
        json={"expected_head_revision_id": None, "manifest": manifest(*documents)},
        headers=protocol.headers(protocol.session),
    )
    assert published.status_code == 201, published.text
    protocol.source = published.json()
    protocol.proposal["source_revision_id"] = protocol.source["revision_id"]
    headers = protocol.headers(protocol.session)
    response = post(protocol, headers=headers)
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["state"] == "draft" and record["revision"] == 1
    assert record["blocking_codes"] == ["SPECIFICATION_READINESS_UNASSESSED"]
    semantic = canonical_json(expected_pins(protocol))
    assert record["digest"] == hashlib.sha256(semantic).hexdigest()
    assert post(protocol, headers=headers).json() == record
    assert (
        post(protocol, {**protocol.proposal, "acceptance_ids": ["changed"]}, headers).status_code
        == 409
    )
    assert protocol.client.get(protocol.specifications).json() == {
        "items": [record],
        "next_cursor": None,
    }
    head = protocol.client.get(protocol.upload_base).json()
    assert (
        head["head_revision_id"] == protocol.source["revision_id"]
        and head["accepted_specification_head"] is None
    )
    end = protocol.trace.barrier(observer)
    protocol.trace.assert_no_mutations(start, end)
    assert versions(observer, binding) == original_versions
    assert counts(protocol) == [1, 1, 1, 1]
    assert protocol.database.observe(
        "SELECT semantic_content,record FROM aep.workspace_specifications WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(semantic, record)]
    assert (
        protocol.database.observe(
            "SELECT committed,scan_state,scan_quiescent,writer_quiescent FROM aep.workspace_uploads WHERE tenant_id=%s ORDER BY upload_id",
            (protocol.tenant,),
        )
        == [(True, "cleaned", True, True)] * 2
    )
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.commands WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(0,)]
    scans = protocol.database.observe(
        "SELECT scan_intent->>'scan_id' FROM aep.workspace_uploads WHERE tenant_id=%s ORDER BY upload_id",
        (protocol.tenant,),
    )
    record_property("scan_ids", json.dumps([row[0] for row in scans]))
    record_property("specification_state", "draft_only_readiness_unassessed")
    record_property("source_uploads", 2)
    record_property("manifest_and_proposal_provider_mutations", 0)
    record_property("observer", "read_only_SQL_and_live_provider_trace_barriers")
