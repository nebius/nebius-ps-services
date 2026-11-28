"""Independent W-01-C7 / TP-02 / TP-03 authenticated admission oracle.

The declared product workflow starts at each HTTP request. Fixture setup uses
existing real OIDC login and prior admitted task/permission/registry facts; it
never fabricates the request's command, input, receipt or handoff. SQL observers
are independent and read-only. Administrative grant/closure/fault changes are
explicit preconditions for separate request trials, not proof of those writers.

Minimum command-input record: approval_id, purpose, request (the exact three
request fields), binding, actor_principal_id, authentication_evidence_id,
authority_evidence_id, manifest_digest, assessment_digest, source_operation.
The command payload_ref is its command_id, the immutable input table key.
Handoff record retains state=pending and workflow_binding_id. Extra protected
metadata and columns are permitted. No API approval applies a workflow decision,
activates a lease or contacts an upstream provider.
"""

from __future__ import annotations

import copy
import importlib.util
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

pytestmark = pytest.mark.local_network
PROJECT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "aep_task_permission_integration_fixture", PROJECT / "tests/fixtures/task_permissions.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture(scope="module")
def database():
    with fixture.foundation.DatabaseFixture() as result:
        yield result


@pytest.fixture
def world(database):
    with fixture.World(database) as result:
        yield result


def path(world):
    return "/v1/agent-tasks/" + world.task + "/permissions"


def assert_empty(world):
    assert all(not rows for rows in world.outputs().values())


def assert_no_new_output(world, before):
    assert world.outputs() == before


def command_proof(world, response, actor, purpose, decision="approve"):
    assert response.status_code == 202
    receipt = response.json()
    fixture.source_validate("CommandReceipt", receipt)
    assert receipt["status"] == "received" and receipt["projection_version"] == 0
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["location"] == "/v1/commands/" + receipt["command_id"]
    assert response.headers["retry-after"].isdigit()
    assert "idempotency-key-expires-at" in response.headers
    rows = world.outputs()
    identity = receipt["command_id"]
    records = {table: dict(value)[identity] for table, value in rows.items()}
    command, payload = records["commands"], records["command_inputs"]
    fixture.source_validate("Command", command)
    assert records["command_receipts"] == receipt
    assert command["command_id"] == command["payload_ref"] == identity
    assert command["kind"] == "approval"
    assert command["principal_id"] == world.actors[actor][0]
    assert command["tenant_id"] == world.tenant
    assert command["application_project_id"] == world.project
    assert command["workflow_binding_id"] == world.context["workflow_binding_id"]
    assert command["sequence"] == receipt["sequence"]
    assert command["run_id"] == receipt["run_id"] == world.context["binding"]["run_id"]
    assert command["case_id"] == receipt["case_id"] == world.context["binding"]["case_id"]
    assert command["generation"] == receipt["generation"] == world.context["binding"]["generation"]
    assert command["payload_digest"] == fixture.digest(payload)
    challenge = next(
        row for row in world.review["approval_challenges"] if row["purpose"] == purpose
    )
    assert payload["approval_id"] == challenge["approval_id"]
    assert payload["purpose"] == purpose
    assert payload["request"] == {
        "proposal_digest": challenge["proposal_digest"],
        "expected_version": challenge["expected_version"],
        "decision": decision,
    }
    assert payload["binding"] == world.context["binding"]
    assert payload["actor_principal_id"] == world.actors[actor][0]
    assert payload["authentication_evidence_id"] == "fixture-current-authentication"
    assert payload["authority_evidence_id"] == "fixture-current-delegation"
    assert payload["manifest_digest"] == world.review["manifest"]["manifest_digest"]
    assert payload["assessment_digest"] == fixture.digest(world.review["assessment"])
    assert payload["source_operation"] == (
        "approve_proposal" if decision == "approve" else "deny_proposal"
    )
    handoff = records["command_handoffs"]
    assert handoff["state"] == "pending"
    assert handoff["workflow_binding_id"] == command["workflow_binding_id"]
    # The immutable review and its current business state are not applied by ingress.
    assert world.database.observe(
        "SELECT record FROM aep.task_permission_records WHERE tenant_id=%s AND review_id=%s",
        (world.tenant, world.review["review_id"]),
    ) == [(world.review,)]
    return receipt


def test_authenticated_full_and_approval_only_projections(world):
    full = world.actors["full"][1].get(path(world))
    assert full.status_code == 200 and full.json() == world.review
    fixture.source_validate("TaskPermissionFullReview", full.json())
    restricted = world.actors["approver"][1].get(path(world))
    assert restricted.status_code == 200
    value = restricted.json()
    fixture.source_validate("TaskPermissionApprovalReview", value)
    assert value == {
        "view": "approval_only",
        "review_id": world.review["review_id"],
        "version": world.review["version"],
        "approval_challenges": world.review["approval_challenges"],
    }
    assert restricted.headers["cache-control"] == "no-store"
    before = world.outputs()
    broader = world.actors["approver"][1].get(path(world), params={"view": "full"})
    assert broader.status_code == 400
    assert_no_new_output(world, before)
    assert world.actors["outsider"][1].get(path(world)).status_code == 404


def test_full_reader_zero_challenges_and_approver_not_found(database):
    def no_challenges(review, _context):
        review["approval_challenges"] = []

    with fixture.World(database, transform=no_challenges) as world:
        full = world.actors["full"][1].get(path(world))
        assert full.status_code == 200 and full.json() == world.review
        assert world.actors["approver"][1].get(path(world)).status_code == 404
        assert_empty(world)


@pytest.mark.parametrize("purpose", fixture.PURPOSES)
def test_each_purpose_has_its_own_current_challenge_and_command(world, purpose):
    response = world.request("approver", purpose)
    receipt = command_proof(world, response, "approver", purpose)
    assert receipt["sequence"] == 1
    own = world.actors["approver"][1].get(response.headers["location"])
    assert own.status_code == 200 and own.json() == receipt
    assert world.actors["other"][1].get(response.headers["location"]).status_code == 404
    assert world.actors["full"][1].get(response.headers["location"]).status_code == 404


def test_deny_is_a_received_command_not_an_applied_decision(world):
    command_proof(
        world, world.request("approver", decision="deny"), "approver", "task_authorization", "deny"
    )
    assert all(len(rows) == 1 for rows in world.outputs().values())


@pytest.mark.parametrize(
    ("purpose", "field"),
    [
        ("task_authorization", "task_authorization_current"),
        ("access_provisioning", "iam_admin_current"),
        ("evidence_entitlement", "source_owner_current"),
    ],
)
def test_approval_purposes_do_not_confer_other_authority(world, purpose, field):
    world.set_authority("approver", **{field: False})
    before = world.outputs()
    response = world.request("approver", purpose)
    assert response.status_code in (403, 404)
    assert_no_new_output(world, before)
    review = world.actors["approver"][1].get(path(world))
    assert review.status_code == 200
    visible = {row["purpose"] for row in review.json()["approval_challenges"]}
    assert purpose not in visible and visible == set(fixture.PURPOSES) - {purpose}


@pytest.mark.parametrize(
    "changes",
    [
        {"source_entitled": False},
        {"audience_entitled": False},
        {"upstream_allows": False},
        {"separation_of_duties_satisfied": False},
        {"expires_at": "2000-01-01T00:00:00Z"},
        {"purposes": []},
        {"source_entitled": 1},
    ],
)
def test_current_denial_or_malformed_authority_never_grants(world, changes):
    world.set_authority("approver", **changes)
    before = world.outputs()
    assert world.actors["approver"][1].get(path(world)).status_code == 404
    assert world.request("approver").status_code in (403, 404)
    assert_no_new_output(world, before)


def test_portal_role_and_session_revocation_are_rechecked(world):
    person = world.actors["approver"][0]
    with world.connection() as connection:
        connection.execute("DELETE FROM aep.group_memberships WHERE user_id=%s", (person,))
    before = world.outputs()
    assert world.actors["approver"][1].get(path(world)).status_code == 404
    assert world.request("approver").status_code in (403, 404)
    assert_no_new_output(world, before)
    with world.connection() as connection:
        connection.execute("UPDATE aep.sessions SET revoked=true WHERE principal_id=%s", (person,))
    assert world.request("approver").status_code == 401
    assert_no_new_output(world, before)


def test_exact_request_schema_headers_and_versions_deny_before_mutation(world):
    challenge = world.review["approval_challenges"][0]
    body = {
        "proposal_digest": challenge["proposal_digest"],
        "expected_version": challenge["expected_version"],
        "decision": "approve",
    }
    before = world.outputs()
    for field, value in [
        ("expected_version", True),
        ("expected_version", 0),
        ("expected_version", "2"),
        ("proposal_digest", "invalid"),
        ("decision", "deny"),
        ("purpose", "access_provisioning"),
        ("principal_id", world.protocol.person),
    ]:
        response = world.request("approver", body={**body, field: value})
        assert response.status_code == 422
        assert_no_new_output(world, before)
    for field, value in [
        ("expected_version", world.review["version"]),
        ("proposal_digest", "f" * 64),
    ]:
        response = world.request("approver", body={**body, field: value})
        assert response.status_code == 409
        assert_no_new_output(world, before)
    _, _, session = world.actors["approver"]
    base = world.protocol.headers(session)
    for header in ("Idempotency-Key", "X-AEP-Contract-Identity"):
        for replacement in (None, ""):
            headers = dict(base)
            if replacement is None:
                headers.pop(header)
            else:
                headers[header] = replacement
            assert world.request("approver", headers=headers).status_code == 422
            assert_no_new_output(world, before)
    assert (
        world.request(
            "approver", headers={**base, "Idempotency-Key": "invalid.dot.key.1234"}
        ).status_code
        == 422
    )
    assert (
        world.request("approver", headers={**base, "X-AEP-Contract-Identity": "f" * 64}).status_code
        == 409
    )
    assert (
        world.request(
            "approver", headers={**base, "X-CSRF-Token": "synthetic-mismatch"}
        ).status_code
        == 403
    )
    assert (
        world.request(
            "approver", headers={**base, "Origin": "https://foreign.example.invalid"}
        ).status_code
        == 403
    )
    assert_no_new_output(world, before)


def test_committed_duplicate_precedes_closed_stream_but_not_current_access(world):
    from psycopg.types.json import Jsonb

    key = uuid.uuid4().hex
    response = world.request("approver", key=key)
    receipt = command_proof(world, response, "approver", "task_authorization")
    before = world.outputs()
    # A separately declared retry trial begins with a legitimately retained
    # receipt and a fixture-closed stream; no closure-writer qualification.
    with world.connection() as connection:
        connection.execute(
            "UPDATE aep.workflow_bindings SET record=record || %s WHERE workflow_binding_id=%s",
            (Jsonb({"admission_open": False}), world.context["workflow_binding_id"]),
        )
        connection.execute(
            "UPDATE aep.case_fences SET record=record || %s WHERE case_id=%s",
            (Jsonb({"admission_open": False}), world.context["binding"]["case_id"]),
        )
    duplicate = world.request("approver", key=key)
    assert duplicate.status_code == 202 and duplicate.json() == receipt
    assert (
        duplicate.headers["idempotency-key-expires-at"]
        == response.headers["idempotency-key-expires-at"]
    )
    assert_no_new_output(world, before)
    challenge = world.review["approval_challenges"][0]
    changed = {
        "proposal_digest": challenge["proposal_digest"],
        "decision": "approve",
        "expected_version": challenge["expected_version"] + 1,
    }
    assert world.request("approver", key=key, body=changed).status_code == 409
    assert world.request("approver").status_code in (409, 410)
    assert_no_new_output(world, before)
    world.set_authority("approver", upstream_allows=False)
    assert world.request("approver", key=key).status_code in (403, 404)
    assert world.actors["approver"][1].get(response.headers["location"]).status_code == 404
    assert_no_new_output(world, before)


def test_concurrent_distinct_purposes_have_one_ordered_committed_stream(world):
    barrier = Barrier(2)

    def submit(pair):
        actor, purpose = pair
        barrier.wait(timeout=10)
        return actor, purpose, world.request(actor, purpose)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                submit, [("approver", "task_authorization"), ("other", "evidence_entitlement")]
            )
        )
    receipts = [
        command_proof(world, response, actor, purpose) for actor, purpose, response in results
    ]
    assert sorted(row["sequence"] for row in receipts) == [1, 2]
    assert len({row["command_id"] for row in receipts}) == 2
    assert all(len(rows) == 2 for rows in world.outputs().values())
    binding = world.database.observe(
        "SELECT record FROM aep.workflow_bindings WHERE tenant_id=%s AND workflow_binding_id=%s",
        (world.tenant, world.context["workflow_binding_id"]),
    )[0][0]
    assert binding["next_sequence"] == 3


def test_handoff_failure_rolls_back_all_admission_outputs(world):
    from psycopg import sql

    name = "fixture_reject_" + uuid.uuid4().hex
    with world.connection() as connection:
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql AS "
                "$body$ BEGIN IF NEW.tenant_id={} THEN RAISE EXCEPTION 'synthetic handoff rejection'; END IF; RETURN NEW; END $body$"
            ).format(sql.Identifier(name), sql.Literal(world.tenant))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER {} BEFORE INSERT ON aep.command_handoffs FOR EACH ROW EXECUTE FUNCTION aep.{}()"
            ).format(sql.Identifier(name), sql.Identifier(name))
        )
    before = world.outputs()
    retries = world.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s", (world.tenant,)
    )
    try:
        response = world.request("approver")
        assert response.status_code in (500, 503)
        assert_no_new_output(world, before)
        assert (
            world.database.observe(
                "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s", (world.tenant,)
            )
            == retries
        )
        binding = world.database.observe(
            "SELECT record FROM aep.workflow_bindings WHERE tenant_id=%s AND workflow_binding_id=%s",
            (world.tenant, world.context["workflow_binding_id"]),
        )[0][0]
        assert binding["next_sequence"] == 1
    finally:
        with world.connection() as connection:
            connection.execute(
                sql.SQL("DROP TRIGGER {} ON aep.command_handoffs").format(sql.Identifier(name))
            )
            connection.execute(sql.SQL("DROP FUNCTION aep.{}()").format(sql.Identifier(name)))


@pytest.mark.parametrize(
    "field", ["tenant_id", "task_id", "execution_epoch", "application_project_id"]
)
def test_current_binding_substitution_never_admits(world, field):
    from psycopg.types.json import Jsonb

    context = copy.deepcopy(world.context)
    context["binding"][field] = 2 if field == "execution_epoch" else "foreign-synthetic"
    with world.connection() as connection:
        connection.execute(
            "UPDATE aep.task_permission_heads SET record=%s WHERE task_id=%s",
            (Jsonb(context), world.task),
        )
    before = world.outputs()
    assert world.actors["approver"][1].get(path(world)).status_code in (404, 409)
    assert world.request("approver").status_code in (403, 404, 409)
    assert_no_new_output(world, before)


def test_expired_challenge_cannot_be_used(database):
    def expired(review, _context):
        for row in review["approval_challenges"]:
            row["expires_at"] = "2000-01-01T00:00:00Z"

    with fixture.World(database, transform=expired) as world:
        assert world.actors["approver"][1].get(path(world)).status_code == 404
        assert world.request("approver").status_code in (404, 409, 410)
        assert_empty(world)


def test_runtime_rls_and_immutable_evidence(world):
    import psycopg
    from psycopg import sql

    response = world.request("approver")
    command_proof(world, response, "approver", "task_authorization")
    identity = response.json()["command_id"]
    before = world.outputs()
    for tenant, project, expected in [
        (world.tenant, world.project, 1),
        ("foreign-synthetic", world.project, 0),
        (world.tenant, "foreign-project", 0),
    ]:
        with world.database.connect(runtime=True) as connection:
            connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
            connection.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
            assert connection.execute(
                "SELECT count(*) FROM aep.commands WHERE command_id=%s", (identity,)
            ).fetchone() == (expected,)
    for table in fixture.IMMUTABLE_TABLES:
        for operation in ("UPDATE", "DELETE"):
            with (
                pytest.raises(
                    (psycopg.errors.InsufficientPrivilege, psycopg.errors.RaiseException)
                ),
                world.database.connect(runtime=True) as connection,
            ):
                connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.tenant,))
                connection.execute("SELECT set_config('aep.project_id',%s,true)", (world.project,))
                statement = (
                    sql.SQL("UPDATE aep.{} SET record=record WHERE tenant_id=%s")
                    if operation == "UPDATE"
                    else sql.SQL("DELETE FROM aep.{} WHERE tenant_id=%s")
                )
                connection.execute(statement.format(sql.Identifier(table)), (world.tenant,))
    assert_no_new_output(world, before)


def test_cross_tenant_authenticated_principal_cannot_discover(world, database):
    with fixture.World(database) as foreign:
        before = world.outputs()
        assert foreign.actors["full"][1].get(path(world)).status_code == 404
        challenge = world.review["approval_challenges"][0]
        response = foreign.actors["approver"][1].post(
            "/v1/approvals/" + challenge["approval_id"] + "/approve",
            json={
                "decision": "approve",
                "proposal_digest": challenge["proposal_digest"],
                "expected_version": challenge["expected_version"],
            },
            headers=foreign.protocol.headers(foreign.actors["approver"][2]),
        )
        assert response.status_code == 404
        assert_no_new_output(world, before)
        assert_empty(foreign)
