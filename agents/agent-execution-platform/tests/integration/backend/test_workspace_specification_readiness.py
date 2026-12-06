"""Real HTTP/PG readiness boundaries over declared fixture-ready source/assessment.

This file deliberately seeds immutable assessment facts through the service to
isolate database-only GET, historical replay and acceptance without S3 runtime.
The separate native test owns real upload/preview/final-review qualification.
"""

import copy
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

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
from tests.integration.backend.test_workspace_specifications import wait_for_lock
from tests.integration.backend.test_workspace_upload_storage import QUOTA, manifest, ready, store
from tests.integration.backend.test_workspace_upload_storage import workspace as workspace

from ai_support.cloud_workspaces import specification_readiness as parser
from ai_support.cloud_workspaces.specification_assessments import (
    ACCEPT,
    ASSESS,
    SpecificationAssessments,
    proposal_identity,
)
from ai_support.contracts import ContractRegistry
from ai_support.domain import Domain, identifier

pytestmark = pytest.mark.local_network
FIXTURE = (
    Path(__file__).parents[3] / "docs/contracts/fixtures/workspace-specification-readiness.json"
)


def pair():
    value = json.loads(FIXTURE.read_text())
    return value, tuple(value[name].encode() for name in ("requirements", "design"))


def propose(protocol):
    response = protocol.client.post(
        protocol.specifications, json=protocol.proposal, headers=protocol.headers(protocol.session)
    )
    assert response.status_code == 201, response.text
    return response.json()


def target(protocol, record):
    return protocol.specifications + "/" + record["specification_id"]


def review_command(preview):
    return {
        "expected_revision": preview["proposal"]["revision"],
        "digest": preview["proposal"]["digest"],
        "preview_digest": preview["preview_digest"],
        **copy.deepcopy(pair()[0]["semantic_review"]),
    }


@pytest.fixture
def proposed(workspace):
    fixture, contents = pair()
    documents = [ready(workspace, content) for content in contents]
    with store(workspace) as owner:
        source = owner.publish(
            {"expected_head_revision_id": None, "manifest": manifest(*documents)}, quota_limit=QUOTA
        )[1]
    workspace.specifications = workspace.base + "/" + workspace.workspace + "/specifications"
    workspace.source, workspace.documents = source, documents
    workspace.proposal = {
        "source_revision_id": source["revision_id"],
        "requirements_artifact_id": documents[0]["ready_artifact"]["artifact_id"],
        "design_artifact_id": documents[1]["ready_artifact"]["artifact_id"],
        "acceptance_ids": fixture["acceptance_ids"],
    }
    workspace.candidate = propose(workspace)
    return workspace


def seed_assessment(protocol, record, *, blocked=False):
    """Declared setup, not an actual product content-transfer transition."""
    headers = protocol.headers(protocol.session)
    with store(protocol) as owner:
        service = SpecificationAssessments(
            owner.db,
            SimpleNamespace(registry=ContractRegistry()),
            protocol.session,
            protocol.project,
            protocol.workspace,
        )
        current, pins = service.load(record["specification_id"])
        preview, raw = parser.build_preview(proposal_identity(current), pins, *pair()[1])
        command = review_command(preview)
        if blocked:
            command["questions"] = [
                {
                    "question_id": "open-question",
                    "text": "Is the intended scope complete?",
                    "anchors": [{"document": "requirements", "start_byte": 0, "end_byte": 4}],
                    "answer": None,
                }
            ]
        semantic_review, codes = parser.validate_review(command, preview, *pair()[1])
        semantic, content, digest = parser.assessment_identity(
            identifier(),
            proposal_identity(current),
            preview["preview_digest"],
            semantic_review,
            codes,
            {"tenant_id": protocol.tenant, "principal_id": protocol.person},
            datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z"),
        )
        result = Domain.admitted(
            None,
            owner.db,
            protocol.session,
            headers["Idempotency-Key"],
            ASSESS,
            target(protocol, record) + "/readiness-assessment",
            command,
            lambda _: service.save({**semantic, "digest": digest}, content, raw),
        )
    return result[1], command, headers


def accept_body(record, assessment, expected=None):
    return {
        "expected_revision": record["revision"],
        "digest": record["digest"],
        "expected_accepted_head": expected,
        "readiness_assessment_id": assessment["assessment_id"],
        "readiness_assessment_digest": assessment["digest"],
    }


def accept(protocol, record, assessment, *, expected=None, headers=None):
    return protocol.client.post(
        target(protocol, record) + "/accept",
        json=accept_body(record, assessment, expected),
        headers=headers or protocol.headers(protocol.session),
    )


def facts(protocol):
    return [
        protocol.database.observe(
            "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (protocol.tenant,)
        )[0][0]
        for table in ("workspace_specification_assessments", "workspace_specification_acceptances")
    ]


def journal(protocol, operation):
    return [
        protocol.database.observe(
            "SELECT count(*) FROM aep."
            + table
            + " WHERE tenant_id=%s AND "
            + ("operation=%s" if table == "idempotency_requests" else "record->>'operation'=%s"),
            (protocol.tenant, operation),
        )[0][0]
        for table in ("access_audit", "access_outbox", "idempotency_requests")
    ]


def test_historical_assessment_replay_and_get_without_upload_runtime(proposed):
    record, command, headers = seed_assessment(proposed, proposed.candidate)
    url = target(proposed, proposed.candidate) + "/readiness-assessment"
    assert proposed.client.get(url).json() == record
    response = proposed.client.post(url, json=command, headers=headers)
    assert response.status_code == 201 and response.json() == record
    assert (
        proposed.client.post(
            url, json=command, headers=proposed.headers(proposed.session)
        ).status_code
        == 409
    )
    assert (
        proposed.client.post(
            url,
            json={
                **command,
                "review_statement": {**command["review_statement"], "text": "Changed"},
            },
            headers=headers,
        ).status_code
        == 409
    )
    assert facts(proposed) == [1, 0] and journal(proposed, ASSESS) == [1, 1, 1]
    assert proposed.client.get(proposed.specifications).json()["items"][0]["state"] == "ready"
    assert proposed.database.observe(
        "SELECT record->>'state' FROM aep.workspace_specifications WHERE tenant_id=%s",
        (proposed.tenant,),
    ) == [("draft",)]
    for field in ("revision", "anchor"):
        malformed = copy.deepcopy(command)
        if field == "revision":
            malformed["expected_revision"] = 1.0
        else:
            malformed["review_statement"]["anchors"][0]["start_byte"] = 0.0
        assert proposed.client.post(url, json=malformed, headers=headers).status_code == 422


def test_accept_head_history_no_rewind_original_replay_and_unchanged_input(proposed):
    first = proposed.candidate
    a1, _, _ = seed_assessment(proposed, first)
    first_headers = proposed.headers(proposed.session)
    accepted1 = accept(proposed, first, a1, headers=first_headers)
    assert accepted1.status_code == 201 and accepted1.json()["state"] == "accepted"
    head1 = {k: first[k] for k in ("specification_id", "revision", "digest")}
    second = propose(proposed)
    a2, _, _ = seed_assessment(proposed, second)
    assert accept(proposed, second, a2).status_code == 409
    second_headers = proposed.headers(proposed.session)
    accepted2 = accept(proposed, second, a2, expected=head1, headers=second_headers)
    assert accepted2.status_code == 201 and accepted2.json()["state"] == "accepted"
    head2 = {k: second[k] for k in ("specification_id", "revision", "digest")}
    assert accept(proposed, first, a1, expected=head2).status_code == 409
    replay = accept(proposed, first, a1, headers=first_headers)
    assert replay.status_code == 201 and replay.json() == accepted1.json()
    states = {
        r["specification_id"]: r["state"]
        for r in proposed.client.get(proposed.specifications).json()["items"]
    }
    assert states == {
        first["specification_id"]: "superseded",
        second["specification_id"]: "accepted",
    }
    workspace = proposed.client.get(proposed.base + "/" + proposed.workspace).json()
    assert (
        workspace["head_revision_id"] == proposed.source["revision_id"]
        and workspace["accepted_specification_head"] == head2
    )
    assert facts(proposed) == [2, 2] and journal(proposed, ACCEPT) == [2, 2, 2]
    for field in ("revision", "head"):
        malformed = accept_body(second, a2, head1)
        if field == "revision":
            malformed["expected_revision"] = 1.0
        else:
            malformed["expected_accepted_head"] = {**head1, "revision": 1.0}
        assert (
            proposed.client.post(
                target(proposed, second) + "/accept", json=malformed, headers=second_headers
            ).status_code
            == 422
        )
    assert proposed.database.observe(
        "SELECT count(*) FROM aep.commands WHERE tenant_id=%s", (proposed.tenant,)
    ) == [(0,)]


def test_blocked_final_review_requires_new_proposal(proposed):
    assessment, _, _ = seed_assessment(proposed, proposed.candidate, blocked=True)
    assert "SPECIFICATION_QUESTION_UNRESOLVED" in assessment["blocking_codes"]
    assert accept(proposed, proposed.candidate, assessment).status_code == 409
    listing = proposed.client.get(proposed.specifications).json()["items"][0]
    assert listing["state"] == "draft" and listing["blocking_codes"] == assessment["blocking_codes"]
    corrected = propose(proposed)
    clear, _, _ = seed_assessment(proposed, corrected)
    assert (
        clear["blocking_codes"] == []
        and clear["proposal"]["specification_id"] != assessment["proposal"]["specification_id"]
    )
    assert accept(proposed, corrected, clear).status_code == 201


def test_concurrent_accepted_head_cas_admits_exactly_one(proposed):
    first, second = proposed.candidate, propose(proposed)
    a1, _, _ = seed_assessment(proposed, first)
    a2, _, _ = seed_assessment(proposed, second)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = [
            f.result(timeout=15)
            for f in [
                workers.submit(accept, proposed, first, a1),
                workers.submit(accept, proposed, second, a2),
            ]
        ]
    assert sorted(r.status_code for r in results) == [201, 409]
    assert facts(proposed) == [2, 1] and journal(proposed, ACCEPT) == [1, 1, 1]


@pytest.mark.parametrize("role", ["user", "project-administrator"])
def test_private_owner_precedes_stored_assessment_and_accept_replay(proposed, role):
    assessment, command, assessment_headers = seed_assessment(proposed, proposed.candidate)
    accepted_headers = proposed.headers(proposed.session)
    assert (
        accept(proposed, proposed.candidate, assessment, headers=accepted_headers).status_code
        == 201
    )
    become_peer(proposed, role)
    url = target(proposed, proposed.candidate) + "/readiness-assessment"
    extra = (
        "workspace_specifications",
        "workspace_specification_assessments",
        "workspace_specification_acceptances",
    )
    if role == "user":
        assert (
            "project.specifications.read"
            not in proposed.session["project_permissions"]["permissions"]
        )
        denied_headers = proposed.headers(proposed.session)
        before = metadata_read_state(proposed, extra_tables=extra)
        assert proposed.client.get(url).status_code == 403
        assert (
            proposed.client.post(
                url,
                json=command,
                headers={
                    **denied_headers,
                    "Idempotency-Key": assessment_headers["Idempotency-Key"],
                },
            ).status_code
            == 403
        )
        assert (
            accept(
                proposed,
                proposed.candidate,
                assessment,
                headers={**denied_headers, "Idempotency-Key": accepted_headers["Idempotency-Key"]},
            ).status_code
            == 403
        )
        assert metadata_read_state(proposed, extra_tables=extra) == before
        grant_peer_run_operator(proposed)
    assert {
        "project.workspaces.read",
        "project.specifications.read",
        "project.specifications.write",
        "project.specifications.accept",
    } <= set(proposed.session["project_permissions"]["permissions"])
    current_headers = proposed.headers(proposed.session)
    before = metadata_read_state(proposed, extra_tables=extra)
    assert proposed.client.get(url).status_code == 404
    assert (
        proposed.client.post(
            url,
            json=command,
            headers={**current_headers, "Idempotency-Key": assessment_headers["Idempotency-Key"]},
        ).status_code
        == 404
    )
    assert (
        accept(
            proposed,
            proposed.candidate,
            assessment,
            headers={**current_headers, "Idempotency-Key": accepted_headers["Idempotency-Key"]},
        ).status_code
        == 404
    )
    assert metadata_read_state(proposed, extra_tables=extra) == before


@pytest.mark.parametrize(
    "table",
    [
        "workspace_specification_acceptances",
        "cloud_workspaces",
        "access_audit",
        "access_outbox",
        "idempotency_requests",
    ],
)
def test_acceptance_head_fact_and_journals_roll_back_together(proposed, table):
    assessment, _, _ = seed_assessment(proposed, proposed.candidate)
    event = "UPDATE" if table == "cloud_workspaces" else "INSERT"
    with proposed.database.connect() as db:
        runtime_scope(db, proposed)
        db.execute(
            "CREATE FUNCTION aep.reject_readiness() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Synthetic readiness failure'; END $$"
        )
        db.execute(
            f"CREATE TRIGGER reject_readiness BEFORE {event} ON aep.{table} FOR EACH ROW EXECUTE FUNCTION aep.reject_readiness()"
        )
    try:
        assert accept(proposed, proposed.candidate, assessment).status_code == 500
        assert facts(proposed) == [1, 0] and journal(proposed, ACCEPT) == [0, 0, 0]
        assert (
            proposed.client.get(proposed.base + "/" + proposed.workspace).json()[
                "accepted_specification_head"
            ]
            is None
        )
    finally:
        with proposed.database.connect() as db:
            runtime_scope(db, proposed)
            db.execute(f"DROP TRIGGER reject_readiness ON aep.{table}")
            db.execute("DROP FUNCTION aep.reject_readiness()")


def test_forced_private_scope_rls_and_immutable_runtime_grants(proposed):
    assessment, _, _ = seed_assessment(proposed, proposed.candidate)
    assert accept(proposed, proposed.candidate, assessment).status_code == 201
    for table in ("workspace_specification_assessments", "workspace_specification_acceptances"):
        assert proposed.database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=%s::regclass",
            ("aep." + table,),
        ) == [(True, True)]
        for scope in ({}, {"principal": "foreign"}, {"project": "foreign"}, {"tenant": "foreign"}):
            with proposed.database.connect(runtime=True) as db:
                if scope:
                    runtime_scope(db, proposed, **scope)
                assert db.execute("SELECT specification_id FROM aep." + table).fetchall() == []
        for statement in (
            "DELETE FROM aep." + table,
            "UPDATE aep." + table + " SET created_at=created_at",
        ):
            with (
                pytest.raises(InsufficientPrivilege),
                proposed.database.connect(runtime=True) as db,
            ):
                runtime_scope(db, proposed)
                db.execute(statement)


def test_unassessed_and_stale_guards_are_not_acceptance(proposed):
    absent = {"assessment_id": "absent", "digest": "a" * 64}
    assert accept(proposed, proposed.candidate, absent).status_code == 409
    assessment, _, _ = seed_assessment(proposed, proposed.candidate)
    for field, value in (
        ("expected_revision", 2),
        ("digest", "0" * 64),
        ("readiness_assessment_id", "other"),
        ("readiness_assessment_digest", "1" * 64),
    ):
        body = {**accept_body(proposed.candidate, assessment), field: value}
        assert (
            proposed.client.post(
                target(proposed, proposed.candidate) + "/accept",
                json=body,
                headers=proposed.headers(proposed.session),
            ).status_code
            == 409
        )
    assert facts(proposed) == [1, 0] and journal(proposed, ACCEPT) == [0, 0, 0]


def test_expiry_after_historical_receipt_lock_wait_cannot_replay(proposed):
    assessment, command, headers = seed_assessment(proposed, proposed.candidate)
    url = target(proposed, proposed.candidate) + "/readiness-assessment"
    scope = (proposed.tenant, proposed.person, ASSESS, url, headers["Idempotency-Key"])
    with proposed.database.connect() as db:
        runtime_scope(db, proposed)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '0.7 seconds' WHERE tenant_id=%s",
            (proposed.tenant,),
        )
    with ThreadPoolExecutor(max_workers=1) as workers:
        with proposed.database.connect() as blocker:
            runtime_scope(blocker, proposed)
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = workers.submit(proposed.client.post, url, json=command, headers=headers)
            wait_for_lock(proposed, blocker)
            time.sleep(0.9)
        assert pending.result(timeout=10).status_code == 401
    assert facts(proposed) == [1, 0] and journal(proposed, ASSESS) == [1, 1, 1]
    assert proposed.database.observe(
        "SELECT record FROM aep.workspace_specification_assessments WHERE tenant_id=%s",
        (proposed.tenant,),
    ) == [(assessment,)]


def test_suspended_scope_precedes_historical_assessment_and_accept_receipts(proposed):
    assessment, command, headers = seed_assessment(proposed, proposed.candidate)
    acceptance_headers = proposed.headers(proposed.session)
    assert (
        accept(proposed, proposed.candidate, assessment, headers=acceptance_headers).status_code
        == 201
    )
    with proposed.database.connect() as db:
        runtime_scope(db, proposed)
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}','\"suspended\"'::jsonb) WHERE tenant_id=%s AND application_project_id=%s",
            (proposed.tenant, proposed.project),
        )
    url = target(proposed, proposed.candidate) + "/readiness-assessment"
    assert proposed.client.get(url).status_code == 403
    assert proposed.client.post(url, json=command, headers=headers).status_code == 403
    assert (
        accept(proposed, proposed.candidate, assessment, headers=acceptance_headers).status_code
        == 403
    )
    assert facts(proposed) == [1, 1] and journal(proposed, ASSESS) == journal(proposed, ACCEPT) == [
        1,
        1,
        1,
    ]
