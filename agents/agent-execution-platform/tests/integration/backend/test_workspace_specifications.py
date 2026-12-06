"""HTTPS/PG specification boundaries over declared fixture-ready source files.

The separate native test qualifies actual upload and scanner transitions. These
fixtures deliberately isolate proposal persistence without upload configuration.
"""

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg.errors import InsufficientPrivilege
from tests.integration.backend.test_agent_drafts import database as database
from tests.integration.backend.test_cloud_workspaces import (
    become_peer,
    grant_peer_run_operator,
    metadata_read_state,
    runtime_scope,
)
from tests.integration.backend.test_cloud_workspaces import protocol as protocol
from tests.integration.backend.test_workspace_upload_storage import QUOTA, manifest, ready, store
from tests.integration.backend.test_workspace_upload_storage import workspace as workspace

from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network
OPERATION = "create_specification_revision"


@pytest.fixture
def proposal(workspace):
    first, second = ready(workspace), ready(workspace, b"design\n")
    with store(workspace) as service:
        source = service.publish(
            {"expected_head_revision_id": None, "manifest": manifest(first, second)},
            quota_limit=QUOTA,
        )[1]
    workspace.specifications = workspace.base + "/" + workspace.workspace + "/specifications"
    workspace.source, workspace.documents = source, (first, second)
    workspace.proposal = {
        "source_revision_id": source["revision_id"],
        "requirements_artifact_id": first["ready_artifact"]["artifact_id"],
        "design_artifact_id": second["ready_artifact"]["artifact_id"],
        "acceptance_ids": ["AC-2", "AC-1"],
    }
    return workspace


def post(protocol, value=None, headers=None):
    return protocol.client.post(
        protocol.specifications,
        json=protocol.proposal if value is None else value,
        headers=headers or protocol.headers(protocol.session),
    )


def counts(protocol):
    result = [
        protocol.database.observe(
            "SELECT count(*) FROM aep.workspace_specifications WHERE tenant_id=%s",
            (protocol.tenant,),
        )[0][0]
    ]
    for table in ("access_audit", "access_outbox"):
        result.append(
            protocol.database.observe(
                f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s AND record->>'operation'=%s",
                (protocol.tenant, OPERATION),
            )[0][0]
        )
    result.append(
        protocol.database.observe(
            "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND operation=%s",
            (protocol.tenant, OPERATION),
        )[0][0]
    )
    return result


def expected_pins(protocol):
    return {
        "tenant_id": protocol.tenant,
        "application_project_id": protocol.project,
        "cloud_workspace_id": protocol.workspace,
        "source_revision_id": protocol.source["revision_id"],
        "source_manifest_digest": protocol.source["manifest_digest"],
        "requirements": {
            "file_id": protocol.documents[0]["file_id"],
            **{k: protocol.documents[0]["ready_artifact"][k] for k in ("artifact_id", "sha256")},
        },
        "design": {
            "file_id": protocol.documents[1]["file_id"],
            **{k: protocol.documents[1]["ready_artifact"][k] for k in ("artifact_id", "sha256")},
        },
        "acceptance_ids": ["AC-2", "AC-1"],
    }


def test_draft_exact_pins_replay_conflict_heads_and_no_runtime(proposal):
    headers = proposal.headers(proposal.session)
    response = post(proposal, headers=headers)
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["revision"] == 1 and record["state"] == "draft"
    assert record["blocking_codes"] == ["SPECIFICATION_READINESS_UNASSESSED"]
    assert record["acceptance_ids"] == ["AC-2", "AC-1"]
    semantic = canonical_json(expected_pins(proposal))
    assert record["digest"] == hashlib.sha256(semantic).hexdigest()
    assert proposal.database.observe(
        "SELECT record,semantic_content FROM aep.workspace_specifications WHERE tenant_id=%s",
        (proposal.tenant,),
    ) == [(record, semantic)]
    assert response.headers["Location"] == proposal.specifications
    assert (
        response.headers["Cache-Control"] == "no-store"
        and response.headers["Idempotency-Key-Expires-At"]
    )
    assert post(proposal, headers=headers).json() == record
    assert (
        post(proposal, {**proposal.proposal, "acceptance_ids": ["different"]}, headers).status_code
        == 409
    )
    assert proposal.client.get(proposal.specifications).json() == {
        "items": [record],
        "next_cursor": None,
    }
    assert counts(proposal) == [1, 1, 1, 1]
    head = proposal.client.get(proposal.base + "/" + proposal.workspace).json()
    assert head["head_revision_id"] == proposal.source["revision_id"]
    assert head["accepted_specification_head"] is None
    assert proposal.database.observe(
        "SELECT count(*) FROM aep.commands WHERE tenant_id=%s", (proposal.tenant,)
    ) == [(0,)]


def test_historical_source_aliases_same_document_and_new_id(proposal):
    with store(proposal) as service:
        changed = manifest(proposal.documents[0], proposal.documents[0])
        latest = service.publish(
            {"expected_head_revision_id": proposal.source["revision_id"], "manifest": changed},
            quota_limit=QUOTA,
        )[1]
    first, second = post(proposal).json(), post(proposal).json()
    assert first["source_revision_id"] == proposal.source["revision_id"]
    assert (
        first["specification_id"] != second["specification_id"]
        and first["digest"] == second["digest"]
    )
    same = post(
        proposal,
        {
            **proposal.proposal,
            "source_revision_id": latest["revision_id"],
            "design_artifact_id": proposal.proposal["requirements_artifact_id"],
        },
    )
    assert same.status_code == 201
    assert same.json()["requirements_digest"] == same.json()["design_digest"]
    head = proposal.client.get(proposal.base + "/" + proposal.workspace).json()
    assert (
        head["head_revision_id"] == latest["revision_id"]
        and head["accepted_specification_head"] is None
    )


@pytest.mark.parametrize(
    "field", ["source_revision_id", "requirements_artifact_id", "design_artifact_id"]
)
def test_missing_source_or_document_is_atomic(proposal, field):
    assert post(proposal, {**proposal.proposal, field: "absent"}).status_code == 404
    assert counts(proposal) == [0, 0, 0, 0]


def test_unpublished_artifact_and_foreign_workspace_revision_are_denied(proposal):
    unpublished = ready(proposal, b"never published\n")
    assert (
        post(
            proposal,
            {
                **proposal.proposal,
                "design_artifact_id": unpublished["ready_artifact"]["artifact_id"],
            },
        ).status_code
        == 404
    )
    other = proposal.client.post(
        proposal.base,
        json={"name": "Other private workspace"},
        headers=proposal.headers(proposal.session),
    ).json()
    url = proposal.base + "/" + other["cloud_workspace_id"] + "/specifications"
    assert (
        proposal.client.post(
            url, json=proposal.proposal, headers=proposal.headers(proposal.session)
        ).status_code
        == 404
    )
    assert counts(proposal) == [0, 0, 0, 0]


@pytest.mark.parametrize("role", ["user", "project-administrator"])
def test_private_owner_precedes_create_list_and_old_key(proposal, role):
    headers = proposal.headers(proposal.session)
    assert post(proposal, headers=headers).status_code == 201
    become_peer(proposal, role)
    if role == "user":
        assert (
            "project.specifications.read"
            not in proposal.session["project_permissions"]["permissions"]
        )
        before = metadata_read_state(proposal, extra_tables=("workspace_specifications",))
        assert proposal.client.get(proposal.specifications).status_code == 403
        denied_headers = {
            **proposal.headers(proposal.session),
            "Idempotency-Key": headers["Idempotency-Key"],
        }
        assert post(proposal, headers=denied_headers).status_code == 403
        assert metadata_read_state(proposal, extra_tables=("workspace_specifications",)) == before
        grant_peer_run_operator(proposal)
    assert {"project.specifications.read", "project.specifications.write"} <= set(
        proposal.session["project_permissions"]["permissions"]
    )
    before = metadata_read_state(proposal, extra_tables=("workspace_specifications",))
    assert proposal.client.get(proposal.specifications).status_code == 404
    headers = {**proposal.headers(proposal.session), "Idempotency-Key": headers["Idempotency-Key"]}
    assert post(proposal, headers=headers).status_code == 404
    assert counts(proposal) == [1, 1, 1, 1]
    assert metadata_read_state(proposal, extra_tables=("workspace_specifications",)) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("acceptance_ids", []),
        ("acceptance_ids", ["a", "a"]),
        ("acceptance_ids", ["a"] * 101),
        ("acceptance_ids", ["bad\x00id"]),
        ("source_revision_id", "x" * 513),
        ("source_revision_id", "bad\x00id"),
        ("state", "ready"),
    ],
)
def test_invalid_request_creates_no_pair_or_journal(proposal, field, value):
    assert post(proposal, {**proposal.proposal, field: value}).status_code == 422
    assert counts(proposal) == [0, 0, 0, 0]


@pytest.mark.parametrize(
    "table", ["workspace_specifications", "access_audit", "access_outbox", "idempotency_requests"]
)
def test_pair_journal_and_receipt_failure_roll_back_together(proposal, table):
    with proposal.database.connect() as db:
        runtime_scope(db, proposal)
        db.execute(
            "CREATE FUNCTION aep.reject_proposal() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Synthetic failure'; END $$"
        )
        db.execute(
            f"CREATE TRIGGER reject_proposal BEFORE INSERT ON aep.{table} FOR EACH ROW EXECUTE FUNCTION aep.reject_proposal()"
        )
    try:
        assert post(proposal).status_code == 500
        assert counts(proposal) == [0, 0, 0, 0]
    finally:
        with proposal.database.connect() as db:
            runtime_scope(db, proposal)
            db.execute(f"DROP TRIGGER reject_proposal ON aep.{table}")
            db.execute("DROP FUNCTION aep.reject_proposal()")


def test_concurrent_same_key_creates_one_pair(proposal):
    headers = proposal.headers(proposal.session)
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = [
            future.result(timeout=10)
            for future in [workers.submit(post, proposal, headers=headers) for _ in range(2)]
        ]
    assert [r.status_code for r in responses] == [201, 201]
    assert responses[0].json() == responses[1].json() and counts(proposal) == [1, 1, 1, 1]


def wait_for_lock(protocol, blocker):
    deadline = time.monotonic() + 5
    while not protocol.database.observe(
        "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
        (blocker.info.backend_pid,),
    )[0][0]:
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.mark.parametrize("replay", [False, True])
def test_current_grants_rechecked_after_tenant_guard_wait(proposal, replay):
    headers = proposal.headers(proposal.session)
    if replay:
        assert post(proposal, headers=headers).status_code == 201
    with ThreadPoolExecutor(max_workers=1) as workers:
        with proposal.database.connect() as blocker:
            runtime_scope(blocker, proposal)
            blocker.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (proposal.tenant,),
            )
            pending = workers.submit(post, proposal, headers=headers)
            wait_for_lock(proposal, blocker)
            blocker.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
                (proposal.tenant, proposal.project),
            )
        assert pending.result(timeout=10).status_code == 404
    assert counts(proposal) == [int(replay)] * 4


def test_session_expiry_is_rechecked_after_workspace_row_wait(proposal):
    with proposal.database.connect() as db:
        runtime_scope(db, proposal)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '0.7 seconds' WHERE tenant_id=%s",
            (proposal.tenant,),
        )
    with ThreadPoolExecutor(max_workers=1) as workers:
        with proposal.database.connect() as blocker:
            runtime_scope(blocker, proposal)
            blocker.execute(
                "SELECT record FROM aep.cloud_workspaces WHERE tenant_id=%s AND cloud_workspace_id=%s FOR UPDATE",
                (proposal.tenant, proposal.workspace),
            )
            pending = workers.submit(post, proposal)
            wait_for_lock(proposal, blocker)
            time.sleep(0.9)
        assert pending.result(timeout=10).status_code == 401
    assert counts(proposal) == [0, 0, 0, 0]


def test_expiry_during_retry_lock_wait_cannot_replay(proposal):
    headers = proposal.headers(proposal.session)
    assert post(proposal, headers=headers).status_code == 201
    scope = (
        proposal.tenant,
        proposal.person,
        OPERATION,
        proposal.specifications,
        headers["Idempotency-Key"],
    )
    with proposal.database.connect() as db:
        runtime_scope(db, proposal)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '0.7 seconds' WHERE tenant_id=%s",
            (proposal.tenant,),
        )
    with ThreadPoolExecutor(max_workers=1) as workers:
        with proposal.database.connect() as blocker:
            runtime_scope(blocker, proposal)
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = workers.submit(post, proposal, headers=headers)
            wait_for_lock(proposal, blocker)
            time.sleep(0.9)
        assert pending.result(timeout=10).status_code == 401
    assert counts(proposal) == [1, 1, 1, 1]


def test_forced_rls_and_no_runtime_mutation(proposal):
    assert post(proposal).status_code == 201
    for context in ({}, {"principal": "foreign"}, {"project": "foreign"}, {"tenant": "foreign"}):
        with proposal.database.connect(runtime=True) as db:
            if context:
                runtime_scope(db, proposal, **context)
            assert db.execute("SELECT record FROM aep.workspace_specifications").fetchall() == []
    with proposal.database.connect(runtime=True) as db:
        runtime_scope(db, proposal)
        assert len(db.execute("SELECT record FROM aep.workspace_specifications").fetchall()) == 1
    for operation in (
        "UPDATE aep.workspace_specifications SET record=record",
        "DELETE FROM aep.workspace_specifications",
    ):
        with pytest.raises(InsufficientPrivilege), proposal.database.connect(runtime=True) as db:
            runtime_scope(db, proposal)
            db.execute(operation)
    assert proposal.database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.workspace_specifications'::regclass"
    ) == [(True, True)]


def test_stable_pages_and_cursor_scope(proposal):
    expected = {post(proposal).json()["specification_id"] for _ in range(5)}
    seen, cursor = set(), None
    for _ in range(3):
        response = proposal.client.get(
            proposal.specifications, params={"limit": 2, **({"cursor": cursor} if cursor else {})}
        )
        assert response.status_code == 200 and len(response.content) < 1024 * 1024
        page = response.json()
        identities = {r["specification_id"] for r in page["items"]}
        assert not seen & identities
        seen |= identities
        cursor = page["next_cursor"]
    assert seen == expected and cursor is None
    for suffix in ("?limit=0", "?limit=101", "?limit=1&limit=2", "?cursor=invalid", "?other=1"):
        assert proposal.client.get(proposal.specifications + suffix).status_code == 400
    cursor = proposal.client.get(proposal.specifications, params={"limit": 1}).json()["next_cursor"]
    other = proposal.client.post(
        proposal.base, json={"name": "Other"}, headers=proposal.headers(proposal.session)
    ).json()
    other_url = proposal.base + "/" + other["cloud_workspace_id"] + "/specifications"
    assert proposal.client.get(other_url, params={"cursor": cursor}).status_code == 400


def test_large_declared_acceptance_ids_produce_byte_bounded_pages(proposal):
    value = {
        **proposal.proposal,
        "acceptance_ids": [str(index) + "🙂" * 500 for index in range(100)],
    }
    expected = set()
    for _ in range(6):
        response = post(proposal, value)
        assert response.status_code == 201
        expected.add(response.json()["specification_id"])
    first = proposal.client.get(proposal.specifications, params={"limit": 100})
    assert first.status_code == 200 and len(first.content) < 1024 * 1024
    assert first.json()["next_cursor"] is not None
    second = proposal.client.get(
        proposal.specifications, params={"limit": 100, "cursor": first.json()["next_cursor"]}
    )
    assert second.status_code == 200 and len(second.content) < 1024 * 1024
    assert second.json()["next_cursor"] is None
    assert {
        r["specification_id"] for r in first.json()["items"] + second.json()["items"]
    } == expected


def test_current_suspended_scope_precedes_historical_receipt(proposal):
    headers = proposal.headers(proposal.session)
    assert post(proposal, headers=headers).status_code == 201
    with proposal.database.connect() as db:
        runtime_scope(db, proposal)
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}','\"suspended\"'::jsonb) WHERE tenant_id=%s AND application_project_id=%s",
            (proposal.tenant, proposal.project),
        )
    assert post(proposal, headers=headers).status_code == 403
    assert proposal.client.get(proposal.specifications).status_code == 403
    assert counts(proposal) == [1, 1, 1, 1]


def test_malformed_json_and_utf8_identity_are_rejected_before_persistence(proposal):
    headers = {**proposal.headers(proposal.session), "Content-Type": "application/json"}
    for content in (
        b'{"source_revision_id":',
        json.dumps({**proposal.proposal, "source_revision_id": "bad\ud800id"}).encode(),
    ):
        assert (
            proposal.client.post(
                proposal.specifications, content=content, headers=headers
            ).status_code
            == 400
        )
    assert counts(proposal) == [0, 0, 0, 0]
