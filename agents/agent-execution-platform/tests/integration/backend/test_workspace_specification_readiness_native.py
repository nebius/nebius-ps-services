"""Actual HTTPS upload/scan/manifest/preview/final review/acceptance workflow.

Only issuer/bootstrap, bucket and scanner bindings are fixture setup. SQL and
passive provider trace observe facts without pre-satisfying product transitions.
"""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from tests.integration.backend.test_agent_drafts import database as database
from tests.integration.backend.test_workspace_specification_readiness import (
    accept,
    facts,
    journal,
    pair,
    propose,
    review_command,
    target,
)
from tests.integration.backend.test_workspace_upload_native import native as native
from tests.integration.backend.test_workspace_upload_native import send_file, versions
from tests.integration.backend.test_workspace_upload_storage import manifest
from tests.integration.test_workspace_custody_s3 import objects as objects

from ai_support.cloud_workspaces.specification_assessments import ACCEPT, ASSESS
from ai_support.contracts import canonical_json

pytestmark = [
    pytest.mark.local_network,
    pytest.mark.slow,
    pytest.mark.skipif(
        not os.environ.get("AEP_UPLOAD_SCANNER_BINDING"),
        reason="explicit protected source-bound scanner binding required",
    ),
]


def test_actual_upload_preview_immutable_review_race_and_accept(native, record_property):
    protocol, binding, observer = native
    for name, value in {
        "database_owner": protocol.database.owner,
        "database_container": protocol.database.container_id,
        "database_volumes": json.dumps(protocol.database.volume_ids),
        "database_directory": str(protocol.database.directory),
        "api_pid": protocol.server.pid,
        "trace_owner": protocol.trace.owner,
        "trace_directory": str(protocol.trace.directory),
    }.items():
        record_property(name, value)
    fixture, contents = pair()
    documents = [send_file(protocol, content) for content in contents]
    original_versions = versions(observer, binding)
    assert len(original_versions) == 2
    start = protocol.trace.barrier(observer)
    published = protocol.client.post(
        protocol.upload_base + "/revisions",
        json={"expected_head_revision_id": None, "manifest": manifest(*documents)},
        headers=protocol.headers(protocol.session),
    )
    assert published.status_code == 201, published.text
    source = published.json()
    protocol.specifications = protocol.upload_base + "/specifications"
    protocol.proposal = {
        "source_revision_id": source["revision_id"],
        "requirements_artifact_id": documents[0]["ready_artifact"]["artifact_id"],
        "design_artifact_id": documents[1]["ready_artifact"]["artifact_id"],
        "acceptance_ids": fixture["acceptance_ids"],
    }
    candidate = propose(protocol)
    assert candidate["state"] == "draft"
    base = target(protocol, candidate)
    params = {"expected_revision": candidate["revision"], "digest": candidate["digest"]}
    preview_response = protocol.client.get(base + "/readiness-preview", params=params)
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    assert not preview["machine_blocking_codes"] and facts(protocol) == [0, 0]
    preview_identity = {
        key: preview[key]
        for key in ("profile", "proposal", "source", "inventory", "machine_blocking_codes")
    }
    assert hashlib.sha256(canonical_json(preview_identity)).hexdigest() == preview["preview_digest"]
    command = review_command(preview)
    stale = protocol.client.post(
        base + "/readiness-assessment",
        json={**command, "preview_digest": "0" * 64},
        headers=protocol.headers(protocol.session),
    )
    assert stale.status_code == 409 and facts(protocol) == [0, 0]
    headers = [protocol.headers(protocol.session) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = [
            f.result(timeout=30)
            for f in [
                workers.submit(
                    protocol.client.post, base + "/readiness-assessment", json=command, headers=h
                )
                for h in headers
            ]
        ]
    assert sorted(response.status_code for response in responses) == [201, 409], [
        response.status_code for response in responses
    ]
    winner = next(index for index, response in enumerate(responses) if response.status_code == 201)
    assessment = responses[winner].json()
    assert assessment["blocking_codes"] == []
    assert facts(protocol) == [1, 0] and journal(protocol, ASSESS) == [1, 1, 1]
    assert protocol.client.get(protocol.specifications).json()["items"][0]["state"] == "ready"
    before_replay = protocol.trace.barrier(observer)
    replay = protocol.client.post(
        base + "/readiness-assessment", json=command, headers=headers[winner]
    )
    assert replay.status_code == 201 and replay.json() == assessment
    assert protocol.client.get(base + "/readiness-assessment").json() == assessment
    after_replay = protocol.trace.barrier(observer)
    # No product object read may occur during historical replay/assessment GET;
    # Barrier observer requests are ListBuckets and excluded by exact API name.
    replay_events = protocol.trace.events[before_replay:after_replay]
    assert all(event["api"] == "s3.ListBuckets" for event in replay_events)
    accepted = accept(protocol, candidate, assessment)
    assert accepted.status_code == 201 and accepted.json()["state"] == "accepted"
    assert accept(protocol, candidate, assessment).status_code == 409
    workspace = protocol.client.get(protocol.upload_base).json()
    assert workspace["head_revision_id"] == source["revision_id"]
    assert workspace["accepted_specification_head"] == {
        key: candidate[key] for key in ("specification_id", "revision", "digest")
    }
    end = protocol.trace.barrier(observer)
    protocol.trace.assert_no_mutations(start, end)
    assert versions(observer, binding) == original_versions
    assert facts(protocol) == [1, 1] and journal(protocol, ACCEPT) == [1, 1, 1]
    stored = protocol.database.observe(
        "SELECT record,semantic_content,preview_content FROM aep.workspace_specification_assessments WHERE tenant_id=%s",
        (protocol.tenant,),
    )[0]
    assert stored[0] == assessment and bytes(stored[2]) == canonical_json(preview_identity)
    assert hashlib.sha256(bytes(stored[1])).hexdigest() == assessment["digest"]
    assert protocol.database.observe(
        "SELECT record FROM aep.workspace_specifications WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(candidate,)]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.commands WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(0,)]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND state<>'released'",
        (protocol.tenant,),
    ) == [(0,)]
    scans = protocol.database.observe(
        "SELECT scan_intent->>'scan_id' FROM aep.workspace_uploads WHERE tenant_id=%s ORDER BY upload_id",
        (protocol.tenant,),
    )
    record_property("scan_ids", json.dumps([row[0] for row in scans]))
    record_property("source_uploads", 2)
    record_property("immutable_assessments", 1)
    record_property("accepted_heads", 1)
    record_property("execution_commands", 0)
