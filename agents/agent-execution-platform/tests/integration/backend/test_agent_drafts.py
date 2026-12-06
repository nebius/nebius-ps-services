"""HTTP/SQL draft trials with independent storage and isolation observations.

Fixture identity and author grants are setup. Authentication, project creation,
draft writes and retries use the product. No execution or activation is claimed.
"""

import copy
import hashlib
import importlib.util
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from queue import Queue
from threading import Event

import pytest
from fastapi import HTTPException
from psycopg import ServerCursor
from psycopg.errors import InsufficientPrivilege
from psycopg.types.json import Jsonb
from starlette.requests import Request

from ai_support.agents.service import AgentDrafts, wire_size
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import Domain
from ai_support.pagination import Page

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "draft_fixture", ROOT / "tests/fixtures/foundation.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def settings(name="Draft"):
    return {
        "name": name,
        "instructions": "Investigate supplied evidence and cite sources.",
        "template_id": "support-agent",
        "runtime_profile_id": "managed-sdk",
        "model_selection": None,
        "extension_installation_ids": [],
        "output_contract_id": "diagnostic-task-result",
        "resource_profile_id": "unconfigured-runtime",
        "budget_profile_id": "unconfigured-budget",
        "profile": None,
        "description": None,
        "examples": [],
        "reference_selections": [],
        "tool_selections": [],
        "helpers": [],
        "scorer_selection": None,
        "safeguards": {
            "public_web": "off",
            "private_connection_ids": [],
            "workspace_files": "none",
            "code_execution": "off",
            "code_egress": "none",
            "code_destination_ids": [],
            "external_effects": "none",
            "optional_helpers": False,
            "max_helpers": 0,
            "max_parallel_helpers": 0,
            "max_depth": 0,
            "max_model_calls": 10,
            "max_cost_microunits": 1000,
            "max_duration_seconds": 60,
            "memory": "off",
            "background_eligible": False,
        },
    }


@pytest.fixture(scope="module")
def database():
    with fixture.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database):
    with fixture.ProtocolFixture(database) as result:
        assert result.login()[0].status_code == 303
        session = result.client.get("/v1/session").json()
        created = result.client.post(
            f"/v1/tenants/{result.tenant}/projects",
            json={"display_name": "Draft trial"},
            headers=result.headers(session),
        )
        assert created.status_code == 202
        result.project = created.json()["application_project_id"]
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id', %s, true)", (result.tenant,))
            db.execute(
                "INSERT INTO aep.role_assignments "
                "(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) "
                "SELECT tenant_id,'draft-author',group_id,'project-agent-administrator',"
                "application_project_id,1 FROM aep.role_assignments "
                "WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
                (result.tenant, result.project),
            )
        result.base = f"/v1/tenants/{result.tenant}/projects/{result.project}/agents"
        result.session = result.client.get(
            "/v1/session", params={"application_project_id": result.project}
        ).json()
        yield result


def post(protocol, url, body, headers=None):
    return protocol.client.post(
        url, json=body, headers=headers or protocol.headers(protocol.session)
    )


def test_save_replay_revision_and_immutable_predecessor(protocol):
    headers = protocol.headers(protocol.session)
    request = {"settings": settings()}
    before = protocol.database.observe(
        "SELECT count(*) FROM aep.commands WHERE tenant_id=%s", (protocol.tenant,)
    )
    saved = post(protocol, protocol.base, request, headers)
    assert saved.status_code == 201
    first = saved.json()
    assert first["state"] == "draft" and first["active_revision"] is None
    assert (
        first["candidate_digest"] == hashlib.sha256(canonical_json(request["settings"])).hexdigest()
    )
    assert post(protocol, protocol.base, request, headers).json() == first
    changed = copy.deepcopy(request)
    changed["settings"]["name"] = "Different"
    assert post(protocol, protocol.base, changed, headers).status_code == 409
    location = saved.headers["location"]
    revision = {"expected_revision": 1, "settings": changed["settings"]}
    revision_headers = protocol.headers(protocol.session)
    revised = post(protocol, location + "/revisions", revision, revision_headers)
    assert revised.status_code == 200
    assert revised.json()["revision"] == 2 and revised.json()["active_revision"] is None
    assert protocol.client.get(location).json() == revised.json()
    assert (
        post(protocol, location + "/revisions", revision, revision_headers).json() == revised.json()
    )
    assert post(protocol, location + "/revisions", revision).status_code == 409
    assert post(protocol, protocol.base, request, headers).json() == first
    rows = protocol.database.observe(
        "SELECT revision,settings FROM aep.agent_definitions WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    )
    assert rows == [(1, request["settings"]), (2, changed["settings"])]
    assert (
        protocol.database.observe(
            "SELECT count(*) FROM aep.commands WHERE tenant_id=%s", (protocol.tenant,)
        )
        == before
    )
    with protocol.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        assert db.execute("SELECT count(*) FROM aep.agent_definitions").fetchone() == (2,)
        with pytest.raises(InsufficientPrivilege), db.transaction():
            db.execute("UPDATE aep.agent_definitions SET settings='{}'")
        with pytest.raises(InsufficientPrivilege), db.transaction():
            db.execute("DELETE FROM aep.agent_definitions")
        db.execute("SELECT set_config('aep.project_id','foreign',true)")
        assert db.execute("SELECT count(*) FROM aep.agent_definitions").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM aep.agent_definition_heads").fetchone() == (0,)
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.other_tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        assert db.execute("SELECT count(*) FROM aep.agent_definitions").fetchone() == (0,)


def test_concurrent_creates_and_revision_cas(protocol):
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(
                lambda _: post(protocol, protocol.base, {"settings": settings()}, headers), range(2)
            )
        )
    assert [r.status_code for r in responses] == [201, 201]
    assert responses[0].json() == responses[1].json()
    location = responses[0].headers["location"]

    def revise(name):
        return post(
            protocol, location + "/revisions", {"expected_revision": 1, "settings": settings(name)}
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(revise, ["Left", "Right"]))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.agent_definitions WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(2,)]


@pytest.mark.parametrize("operation", ["revisions", "disable"])
def test_agent_lock_wait_does_not_block_session_bootstrap(protocol, operation):
    saved = post(protocol, protocol.base, {"settings": settings()})
    assert saved.status_code == 201
    location = saved.headers["location"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        with protocol.database.connect(runtime=True) as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            blocker.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
            assert blocker.execute(
                "SELECT revision FROM aep.agent_definition_heads "
                "WHERE agent_definition_id=%s FOR UPDATE",
                (saved.json()["agent_definition_id"],),
            ).fetchone() == (1,)
            # Timing fixture only: hold the existing head without changing it.
            pending = executor.submit(
                post,
                protocol,
                location + "/" + operation,
                {"expected_revision": 1, "settings": settings("Replacement")}
                if operation == "revisions"
                else {"expected_revision": 1, "candidate_digest": saved.json()["candidate_digest"]},
            )
            try:
                deadline = time.monotonic() + 5
                while not protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline, "HTTP revision did not reach the head lock"
                    time.sleep(0.01)
                bootstrap = executor.submit(protocol.client.get, "/v1/session")
                completed, _ = wait([bootstrap], timeout=2)
                assert not pending.done(), "Revision escaped the held head lock"
            finally:
                blocker.rollback()
        revised = pending.result(timeout=5)
        assert revised.status_code == 200
        assert revised.json()["revision"] == (2 if operation == "revisions" else 1)
        if operation == "disable":
            assert revised.json()["state"] == "disabled"
        assert bootstrap.result(timeout=5).status_code == 200
    assert completed, "Session bootstrap stalled until the unrelated draft head lock was released"
    rows = protocol.database.observe(
        "SELECT revision,settings->>'name' FROM aep.agent_definitions "
        "WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    )
    assert rows == (
        [(1, "Draft"), (2, "Replacement")] if operation == "revisions" else [(1, "Draft")]
    )


def test_pages_scope_binding_and_wire_size(protocol):
    expected = set()
    for name in ("First", "Second", "Third"):
        draft = settings(name)
        draft["instructions"] = "🌱" * 32768
        draft["description"] = "🌱" * 16000
        draft["examples"] = [str(i) + "🌱" * 15999 for i in range(10)]
        saved = post(protocol, protocol.base, {"settings": draft})
        assert saved.status_code == 201
        expected.add(saved.json()["agent_definition_id"])
    observed, cursor = [], None
    for _ in range(4):
        response = protocol.client.get(
            protocol.base, params={"limit": "100", **({"cursor": cursor} if cursor else {})}
        )
        assert response.status_code == 200 and len(response.content) <= 1024 * 1024
        page = response.json()
        assert len(page["items"]) == 1  # Byte bound is tighter than the requested count.
        observed.extend(item["agent_definition_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(observed) == 3 and set(observed) == expected
    for query in ("limit=0", "limit=101", "limit=1&limit=2", "unknown=x", "cursor=forged"):
        assert protocol.client.get(protocol.base + "?" + query).status_code == 400
    location = protocol.base + "/" + observed[0]
    assert protocol.client.get(location + "?unknown=x").status_code == 400
    assert protocol.client.get(location.replace(protocol.project, "foreign")).status_code == 404
    assert (
        protocol.client.get(location.replace(protocol.tenant, protocol.other_tenant)).status_code
        == 404
    )
    assert protocol.client.get(protocol.base + "/missing").status_code == 404


def test_replay_rechecks_authority_and_suspension(protocol):
    headers = protocol.headers(protocol.session)
    body = {"settings": settings()}
    saved = post(protocol, protocol.base, body, headers)
    assert saved.status_code == 201
    location = saved.headers["location"]
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='draft-author'",
            (protocol.tenant,),
        )
    assert post(protocol, protocol.base, body, headers).status_code == 403
    assert (
        post(
            protocol, location + "/revisions", {"expected_revision": 1, "settings": settings()}
        ).status_code
        == 403
    )
    assert protocol.client.get(location).status_code == 200  # Read permission is independent.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',%s) WHERE tenant_id=%s AND application_project_id=%s",
            (Jsonb("suspended"), protocol.tenant, protocol.project),
        )
    assert protocol.client.get(location).status_code == 403
    assert protocol.client.get(protocol.base).status_code == 403
    assert post(protocol, protocol.base, body, headers).status_code == 403
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.agent_definitions WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(1,)]


def test_reject_invalid_settings_and_mutation_guards_without_writes(protocol):
    before = protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s", (protocol.tenant,)
    )
    for change in (
        {"name": "   "},
        {"instructions": "\t\n"},
        {"template_id": "uploaded-code"},
        {"output_contract_id": "task-result"},
        {"unexpected": True},
        {"profile": {"profile_id": "missing", "revision": 1, "digest": "a" * 64}},
    ):
        draft = settings()
        draft.update(change)
        assert post(protocol, protocol.base, {"settings": draft}).status_code == 422
    for field, value, status in (
        ("Origin", "https://foreign.invalid", 403),
        ("X-CSRF-Token", "wrong", 403),
        ("X-AEP-Contract-Identity", "0" * 64, 409),
        ("Idempotency-Key", "short", 400),
    ):
        headers = protocol.headers(protocol.session)
        headers[field] = value
        assert (
            post(protocol, protocol.base, {"settings": settings()}, headers).status_code == status
        )
    assert (
        protocol.database.observe(
            "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s", (protocol.tenant,)
        )
        == before
    )
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.agent_definitions WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(0,)]


def test_transaction_failure_leaves_no_partial_draft_or_receipt(protocol):
    # Declared failure injection after immutable revision insertion, before its head.
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_draft_head() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fixture head failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_draft_head BEFORE INSERT ON aep.agent_definition_heads FOR EACH ROW EXECUTE FUNCTION aep.reject_draft_head()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert post(protocol, protocol.base, {"settings": settings()}, headers).status_code == 500
        for table in ("agent_definitions", "agent_definition_heads"):
            assert protocol.database.observe(
                "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (protocol.tenant,)
            ) == [(0,)]
        assert protocol.database.observe(
            "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND retry_key=%s",
            (protocol.tenant, headers["Idempotency-Key"]),
        ) == [(0,)]
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_draft_head ON aep.agent_definition_heads")
            db.execute("DROP FUNCTION aep.reject_draft_head()")
    assert post(protocol, protocol.base, {"settings": settings()}, headers).status_code == 201


def test_migration_replay_and_preserved_active_revision(protocol):
    from ai_support.db.migrate import migrate

    saved = post(protocol, protocol.base, {"settings": settings()})
    assert saved.status_code == 201
    location = saved.headers["location"]
    before = protocol.client.get(location).json()
    migrate(protocol.database.migration_urls, protocol.database.bindings)
    assert protocol.client.get(location).json() == before
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.application_migrations WHERE version=6"
    ) == [(1,)]
    # Synthetic active predecessor tests revision preservation, not activation.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute(
            "UPDATE aep.agent_definition_heads SET state='active',active_revision=1,blocking_codes='[]' WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
    revised = post(
        protocol,
        location + "/revisions",
        {"expected_revision": 1, "settings": settings("Replacement")},
    )
    assert revised.status_code == 200
    assert revised.json()["state"] == "draft"
    assert revised.json()["revision"] == 2 and revised.json()["active_revision"] == 1
    assert protocol.database.observe(
        "SELECT settings FROM aep.agent_definitions WHERE tenant_id=%s AND revision=1",
        (protocol.tenant,),
    ) == [(before["settings"],)]


def test_disable_preserves_history_and_cannot_be_undone_by_draft_save(protocol):
    saved = post(protocol, protocol.base, {"settings": settings()})
    assert saved.status_code == 201
    location, initial = saved.headers["location"], saved.json()
    # Synthetic active head is fixture setup, not activation or execution proof.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute(
            "UPDATE aep.agent_definition_heads SET state='active',active_revision=1,"
            "blocking_codes='[]' WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
    request = {"expected_revision": 1, "candidate_digest": initial["candidate_digest"]}
    headers = protocol.headers(protocol.session)
    history_before = protocol.database.observe(
        "SELECT revision,settings,candidate_digest,created_at FROM aep.agent_definitions "
        "WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    )
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda _: post(protocol, location + "/disable", request, headers), range(2)
            )
        )
    assert [response.status_code for response in results] == [200, 200]
    disabled = {**initial, "state": "disabled", "blocking_codes": ["agent_disabled"]}
    assert results[0].json() == results[1].json() == disabled
    assert results[0].headers["location"] == location
    assert results[0].headers["cache-control"] == "no-store"
    assert protocol.client.get(location).json() == disabled
    assert (
        protocol.database.observe(
            "SELECT revision,settings,candidate_digest,created_at FROM aep.agent_definitions "
            "WHERE tenant_id=%s ORDER BY revision",
            (protocol.tenant,),
        )
        == history_before
    )
    assert protocol.database.observe(
        "SELECT state,active_revision,revision FROM aep.agent_definition_heads WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [("disabled", None, 1)]
    revised = post(
        protocol,
        location + "/revisions",
        {
            "expected_revision": 1,
            "settings": settings("After disable"),
        },
    )
    assert revised.status_code == 200
    assert revised.json()["active_revision"] is None
    assert revised.json()["state"] == "draft"
    # A receipt returns its exact earlier result without disabling a newer draft.
    assert post(protocol, location + "/disable", request, headers).json() == disabled
    assert post(protocol, location + "/disable", request).status_code == 409
    assert protocol.client.get(location).json() == revised.json()
    assert protocol.database.observe(
        "SELECT revision,settings,candidate_digest,created_at FROM aep.agent_definitions "
        "WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    )[0][:3] == (1, initial["settings"], initial["candidate_digest"])
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.commands WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(0,)]


def test_disable_guards_and_scope_leave_no_effect_or_receipt(protocol):
    saved = post(protocol, protocol.base, {"settings": settings()})
    location, initial = saved.headers["location"], saved.json()
    command = {"expected_revision": 1, "candidate_digest": initial["candidate_digest"]}
    before = protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s",
        (protocol.tenant,),
    )
    for changes, status in (
        ({"candidate_digest": "0" * 64}, 409),
        ({"expected_revision": 2}, 409),
        ({"expected_revision": 0}, 422),
        ({"candidate_digest": "invalid"}, 422),
        ({"settings": settings()}, 422),
    ):
        assert post(protocol, location + "/disable", {**command, **changes}).status_code == status
    for field, value, status in (
        ("Origin", "https://foreign.invalid", 403),
        ("X-CSRF-Token", "wrong", 403),
        ("X-AEP-Contract-Identity", "0" * 64, 409),
        ("Idempotency-Key", "short", 400),
    ):
        headers = protocol.headers(protocol.session)
        headers[field] = value
        assert post(protocol, location + "/disable", command, headers).status_code == status
    for path in (
        location.replace(protocol.project, "foreign"),
        location.replace(protocol.tenant, protocol.other_tenant),
        protocol.base + "/missing",
    ):
        assert post(protocol, path + "/disable", command).status_code == 404
    assert post(protocol, location + "/disable?unknown=x", command).status_code == 400
    assert protocol.client.get(location).json() == initial
    assert (
        protocol.database.observe(
            "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        == before
    )


def test_disable_replay_rechecks_current_authority_and_project(protocol):
    saved = post(protocol, protocol.base, {"settings": settings()})
    location = saved.headers["location"]
    command = {"expected_revision": 1, "candidate_digest": saved.json()["candidate_digest"]}
    headers = protocol.headers(protocol.session)
    assert post(protocol, location + "/disable", command, headers).status_code == 200
    assert (
        post(
            protocol, location + "/disable", {**command, "expected_revision": 2}, headers
        ).status_code
        == 409
    )
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='draft-author'",
            (protocol.tenant,),
        )
    assert post(protocol, location + "/disable", command, headers).status_code == 403
    assert post(protocol, location + "/disable", command).status_code == 403
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',%s) WHERE tenant_id=%s AND application_project_id=%s",
            (Jsonb("suspended"), protocol.tenant, protocol.project),
        )
    assert post(protocol, location + "/disable", command, headers).status_code == 403


def test_disable_receipt_failure_rolls_back_head(protocol):
    saved = post(protocol, protocol.base, {"settings": settings()})
    location, initial = saved.headers["location"], saved.json()
    command = {"expected_revision": 1, "candidate_digest": initial["candidate_digest"]}
    headers = protocol.headers(protocol.session)
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute(
            "UPDATE aep.agent_definition_heads SET state='active',active_revision=1,"
            "blocking_codes='[]' WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
    initial = protocol.client.get(location).json()
    # Fail after the product head update, at its receipt insertion.
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_disable_receipt() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fixture receipt failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_disable_receipt BEFORE INSERT ON aep.idempotency_requests FOR EACH ROW WHEN (NEW.operation='disable_project_agent') EXECUTE FUNCTION aep.reject_disable_receipt()"
        )
    try:
        assert post(protocol, location + "/disable", command, headers).status_code == 500
        assert protocol.client.get(location).json() == initial
        assert protocol.database.observe(
            "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND retry_key=%s",
            (protocol.tenant, headers["Idempotency-Key"]),
        ) == [(0,)]
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_disable_receipt ON aep.idempotency_requests")
            db.execute("DROP FUNCTION aep.reject_disable_receipt()")
    assert post(protocol, location + "/disable", command, headers).status_code == 200


@pytest.mark.parametrize("expected_revision", [1, 2])
def test_waiting_disable_uses_committed_head(protocol, expected_revision):
    saved = post(protocol, protocol.base, {"settings": settings()})
    identity, location = saved.json()["agent_definition_id"], saved.headers["location"]
    saved_revision, release = Event(), Event()
    writer_pid, waiter_pid = Queue(), Queue()
    domain = Domain(None, ContractRegistry(), b"d" * 32, {}, "fixture")
    replacement = settings("Replacement")

    def write(disabling):
        value = (
            {
                "expected_revision": expected_revision,
                "candidate_digest": hashlib.sha256(
                    canonical_json(replacement if expected_revision == 2 else settings())
                ).hexdigest(),
            }
            if disabling
            else {"expected_revision": 1, "settings": replacement}
        )
        try:
            with (
                protocol.database.connect(runtime=True) as db,
                tenant_transaction(
                    db, tenant_id=protocol.tenant, principal_id=protocol.session["principal_id"]
                ),
            ):
                db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
                (waiter_pid if disabling else writer_pid).put(db.info.backend_pid)
                service = AgentDrafts(db, domain, protocol.session, protocol.project)
                result = domain.admitted(
                    db,
                    protocol.session,
                    uuid.uuid4().hex,
                    "disable_project_agent" if disabling else "revise_project_agent",
                    location + ("/disable" if disabling else "/revisions"),
                    value,
                    lambda _: (
                        service.disable(value, identity)
                        if disabling
                        else service.save(value, identity)
                    ),
                )
                if not disabling:
                    # Only delay commit after product writes; never synthesize the revision.
                    saved_revision.set()
                    assert release.wait(10), "Fixture commit gate was not released"
                return result[0], result[1]
        except HTTPException as exc:
            return exc.status_code, None

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(write, False)
        try:
            assert saved_revision.wait(10), "Product revision did not reach commit gate"
            blocker = writer_pid.get(timeout=1)
            second = pool.submit(write, True)
            waiter = waiter_pid.get(timeout=1)
            deadline = time.monotonic() + 5
            while not protocol.database.observe(
                "SELECT %s=ANY(pg_blocking_pids(%s))", (blocker, waiter)
            )[0][0]:
                assert time.monotonic() < deadline, "Disable did not wait on the writer"
                time.sleep(0.01)
            assert protocol.database.observe(
                "SELECT revision FROM aep.agent_definition_heads WHERE tenant_id=%s",
                (protocol.tenant,),
            ) == [(1,)]
        finally:
            release.set()
        assert first.result(timeout=5)[0] == 200
        status, record = second.result(timeout=5)
    assert status == (409 if expected_revision == 1 else 200)
    if record is not None:
        assert record["revision"] == 2 and record["settings"] == replacement
        assert record["state"] == "disabled" and record["active_revision"] is None
    assert protocol.database.observe(
        "SELECT revision,state FROM aep.agent_definition_heads WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(2, "draft" if expected_revision == 1 else "disabled")]


def test_catalog_provenance_and_current_read_authority(protocol):
    profiles = protocol.client.get(protocol.base.removesuffix("agents") + "agent-profiles").json()[
        "items"
    ]
    profile = next(p for p in profiles if p["template_id"] == "support-agent")
    draft = settings()
    draft["profile"] = {key: profile[key] for key in ("profile_id", "revision", "digest")}
    assert post(protocol, protocol.base, {"settings": draft}).status_code == 201
    draft["profile"]["revision"] += 1
    assert post(protocol, protocol.base, {"settings": draft}).status_code == 422
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id IN ('user','project-agent-administrator')",
            (protocol.tenant,),
        )
    # Remaining project administration does not confer agent content access.
    assert protocol.client.get(protocol.base).status_code == 403


def test_unsupported_database_text_is_rejected_before_admission(protocol):
    saved = post(protocol, protocol.base, {"settings": settings()})
    assert saved.status_code == 201
    before = protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s", (protocol.tenant,)
    )
    for field, value in (("instructions", "before\x00after"), ("examples", ["\x00"])):
        draft = settings()
        draft[field] = value
        for path, body in (
            (protocol.base, {"settings": draft}),
            (saved.headers["location"] + "/revisions", {"expected_revision": 1, "settings": draft}),
        ):
            assert post(protocol, path, body).status_code == 422
    assert (
        protocol.database.observe(
            "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s", (protocol.tenant,)
        )
        == before
    )
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.agent_definitions WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(1,)]


@pytest.mark.parametrize("identity", ["%00", "x" * 513])
def test_invalid_agent_path_identity_never_reaches_storage(protocol, identity):
    path = protocol.base + "/" + identity
    assert protocol.client.get(path).status_code == 422
    response = post(protocol, path + "/revisions", {"expected_revision": 1, "settings": settings()})
    assert response.status_code == 422
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.agent_definitions WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(0,)]


def test_large_collection_retrieves_only_bounded_lookahead(protocol):
    draft = settings()
    draft["instructions"] = "🌱" * 32768
    draft["description"] = "🌱" * 16000
    draft["examples"] = [str(i) + "🌱" * 15999 for i in range(10)]
    saved = post(protocol, protocol.base, {"settings": draft})
    assert saved.status_code == 201
    # Declared load fixture: clone one product-created draft into 100 more heads.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute(
            "INSERT INTO aep.agent_definitions SELECT tenant_id,application_project_id,"
            "agent_definition_id || '-' || n,revision,settings,candidate_digest,created_at,created_by "
            "FROM aep.agent_definitions CROSS JOIN generate_series(1,100) n WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        db.execute(
            "INSERT INTO aep.agent_definition_heads SELECT tenant_id,application_project_id,"
            "agent_definition_id,revision,NULL,sha256(convert_to(agent_definition_id,'UTF8')),"
            "'draft','[\"configuration_not_checked\"]'::jsonb FROM aep.agent_definitions "
            "WHERE tenant_id=%s ON CONFLICT DO NOTHING",
            (protocol.tenant,),
        )
    fetched = []

    class ObservedCursor(ServerCursor):
        def __next__(self):
            row = super().__next__()
            fetched.append((self.pgresult.ntuples, wire_size(row[7])))
            return row

    with protocol.database.connect(runtime=True) as db:
        db.server_cursor_factory = ObservedCursor
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        page = Page(
            Request({"type": "http", "query_string": b"limit=100"}),
            b"p" * 32,
            protocol.session,
            [protocol.project],
            "agent-definitions",
            protocol.project,
        )
        result = AgentDrafts(db, None, protocol.session, protocol.project).listing(page)
        assert len(result["items"]) == 1 and result["next_cursor"]
        assert db.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
    assert len(fetched) == 2 and all(count == 1 for count, _ in fetched)
    assert sum(size for _, size in fetched) < 2 * 1024 * 1024
