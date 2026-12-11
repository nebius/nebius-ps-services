"""HTTP/SQL draft trials with independent storage and isolation observations.

Fixture identity and author grants are setup. Authentication, project creation,
draft writes and retries use the product. No execution or activation is claimed.
"""

import copy
import hashlib
import importlib.util
import json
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


def draft_effects(protocol):
    """Read only the draft and command effects relevant to admission."""
    return tuple(
        protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (protocol.tenant,)
        )
        for table in (
            "agent_definitions",
            "agent_definition_heads",
            "idempotency_requests",
            "commands",
        )
    )


def test_exact_revision_type_precedes_first_admission_and_historical_replay(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location = created.headers["location"]
    body = {"expected_revision": 1, "settings": settings("Second")}
    malformed = {**body, "expected_revision": 1.0}
    assert canonical_json(body) == canonical_json(malformed)
    headers = protocol.headers(protocol.session)
    before = draft_effects(protocol)
    assert post(protocol, location + "/revisions", malformed, headers).status_code == 422
    assert draft_effects(protocol) == before
    saved = post(protocol, location + "/revisions", body, headers)
    assert saved.status_code == 200 and saved.json()["revision"] == 2
    later = post(
        protocol, location + "/revisions", {"expected_revision": 2, "settings": settings("Third")}
    )
    assert later.status_code == 200 and later.json()["revision"] == 3
    before = draft_effects(protocol)
    assert post(protocol, location + "/revisions", malformed, headers).status_code == 422
    replay = post(protocol, location + "/revisions", body, headers)
    assert replay.status_code == 200 and replay.json() == saved.json()
    assert protocol.client.get(location).json() == later.json()
    assert draft_effects(protocol) == before


@pytest.mark.parametrize("revision", [False, True])
def test_exact_profile_revision_type_precedes_first_admission_and_replay(protocol, revision):
    profiles = protocol.client.get(protocol.base.removesuffix("agents") + "agent-profiles")
    assert profiles.status_code == 200
    profile = next(p for p in profiles.json()["items"] if p["template_id"] == "support-agent")
    draft = settings()
    draft["profile"] = {key: profile[key] for key in ("profile_id", "revision", "digest")}
    url = protocol.base
    if revision:
        created = post(protocol, url, {"settings": settings()})
        assert created.status_code == 201
        url = created.headers["location"] + "/revisions"
    body = {"settings": draft, **({"expected_revision": 1} if revision else {})}
    malformed = copy.deepcopy(body)
    malformed["settings"]["profile"]["revision"] = float(profile["revision"])
    assert canonical_json(body) == canonical_json(malformed)
    headers = protocol.headers(protocol.session)
    before = draft_effects(protocol)
    assert post(protocol, url, malformed, headers).status_code == 422
    assert draft_effects(protocol) == before
    saved = post(protocol, url, body, headers)
    assert saved.status_code == (200 if revision else 201)
    before = draft_effects(protocol)
    assert post(protocol, url, malformed, headers).status_code == 422
    replay = post(protocol, url, body, headers)
    assert replay.status_code == saved.status_code and replay.json() == saved.json()
    assert draft_effects(protocol) == before


def test_locked_revision_ceiling_preserves_head_active_predecessor_and_receipts(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    identity = created.json()["agent_definition_id"]
    location = created.headers["location"]
    ceiling = 2**53 - 1
    # Declared fixture boundary: an existing valid draft is cloned to the ceiling.
    # This does not claim billions of revisions or successful agent activation.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute(
            "INSERT INTO aep.agent_definitions SELECT tenant_id,application_project_id,"
            "agent_definition_id,%s,settings,candidate_digest,created_at,created_by "
            "FROM aep.agent_definitions WHERE tenant_id=%s AND agent_definition_id=%s",
            (ceiling, protocol.tenant, identity),
        )
        db.execute(
            "UPDATE aep.agent_definition_heads SET revision=%s,active_revision=1 "
            "WHERE tenant_id=%s AND agent_definition_id=%s",
            (ceiling, protocol.tenant, identity),
        )
    before = draft_effects(protocol)
    head = protocol.client.get(location)
    assert head.status_code == 200 and head.json()["revision"] == ceiling
    rejected = post(
        protocol,
        location + "/revisions",
        {"expected_revision": ceiling, "settings": settings("No successor")},
    )
    assert rejected.status_code == 409
    assert protocol.client.get(location).json() == head.json()
    assert head.json()["active_revision"] == 1
    assert draft_effects(protocol) == before


def test_current_authority_precedes_integral_float_replay_rejection(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    url = created.headers["location"] + "/revisions"
    body = {"expected_revision": 1, "settings": settings("Second")}
    headers = protocol.headers(protocol.session)
    assert post(protocol, url, body, headers).status_code == 200
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='draft-author'",
            (protocol.tenant,),
        )
    before = draft_effects(protocol)
    assert post(protocol, url, {**body, "expected_revision": 1.0}, headers).status_code == 403
    assert draft_effects(protocol) == before


def test_save_replay_revision_and_immutable_predecessor(protocol):
    headers = protocol.headers(protocol.session)
    request = {"settings": settings()}
    # Unresolved capability references are inert draft content, not provisioned access.
    request["settings"].update(
        description="Keep the saved capability selections when revising limits.",
        examples=["Retain the cited diagnostic evidence."],
        model_selection={
            "configuration_id": "unconfigured-model",
            "caching": None,
            "settings": {
                "reasoning_effort": "medium",
                "temperature": 0.25,
                "max_output_tokens": 512,
            },
            "settings_capability_digest": None,
        },
        extension_installation_ids=["unconfigured-extension"],
        reference_selections=[
            {
                "source_id": "unconfigured-reference",
                "source_revision": "reference-revision-2",
                "classification": "internal",
                "purpose": "reference",
                "entitlement_required": True,
            }
        ],
        tool_selections=[
            {
                "installation_id": "unconfigured-extension",
                "component_id": "diagnostic-reader",
                "operation_ids": ["inspect"],
                "target_scope_ids": ["unconfigured-target"],
                "connection_binding": None,
            }
        ],
        helpers=[
            {
                "slot_id": "evidence-reviewer",
                "agent_definition_id": "unconfigured-helper",
                "agent_revision": 2,
                "model_selection": None,
                "safeguards": copy.deepcopy(settings()["safeguards"]),
                "max_model_calls": 2,
                "max_cost_microunits": 100,
            }
        ],
        scorer_selection={
            "configuration_id": "unconfigured-scorer",
            "adapter_profile_digest": "a" * 64,
            "rubric_revision": "rubric-2",
            "evaluation_policy_id": "unconfigured-evaluation-policy",
        },
    )
    request["settings"]["safeguards"].update(
        public_web="governed",
        private_connection_ids=["unconfigured-connection"],
        workspace_files="read_selected",
        code_execution="isolated",
        code_egress="allowlisted",
        code_destination_ids=["unconfigured-destination"],
        external_effects="propose",
        optional_helpers=True,
        max_helpers=2,
        max_parallel_helpers=1,
        max_depth=1,
        memory="project_scoped",
        background_eligible=True,
    )
    before = protocol.database.observe(
        "SELECT count(*) FROM aep.commands WHERE tenant_id=%s", (protocol.tenant,)
    )
    saved = post(protocol, protocol.base, request, headers)
    assert saved.status_code == 201
    first = saved.json()
    assert first["state"] == "draft" and first["active_revision"] is None
    assert first["blocking_codes"] == ["configuration_not_checked"]
    assert first["settings"] == request["settings"]
    assert (
        first["candidate_digest"] == hashlib.sha256(canonical_json(request["settings"])).hexdigest()
    )
    assert post(protocol, protocol.base, request, headers).json() == first
    changed = copy.deepcopy(request)
    changed["settings"]["name"] = "Different"
    assert post(protocol, protocol.base, changed, headers).status_code == 409
    changed["settings"]["resource_profile_id"] = "replacement-runtime"
    changed["settings"]["budget_profile_id"] = "replacement-budget"
    changed["settings"]["safeguards"].update(
        max_model_calls=17, max_cost_microunits=2500, max_duration_seconds=120
    )
    location = saved.headers["location"]
    revision = {"expected_revision": 1, "settings": changed["settings"]}
    revision_headers = protocol.headers(protocol.session)
    revised = post(protocol, location + "/revisions", revision, revision_headers)
    assert revised.status_code == 200
    assert revised.json()["revision"] == 2 and revised.json()["active_revision"] is None
    assert revised.json()["state"] == "draft"
    assert revised.json()["blocking_codes"] == ["configuration_not_checked"]
    assert revised.json()["settings"] == changed["settings"]
    assert (
        revised.json()["candidate_digest"]
        == hashlib.sha256(canonical_json(changed["settings"])).hexdigest()
    )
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
    assert protocol.database.observe(
        "SELECT revision,active_revision,state,blocking_codes FROM aep.agent_definition_heads "
        "WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s",
        (protocol.tenant, protocol.project, first["agent_definition_id"]),
    ) == [(2, first["active_revision"], "draft", ["configuration_not_checked"])]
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
        # Keep an independent read grant while removing the only manage grant.
        assigned = db.execute(
            "INSERT INTO aep.role_assignments "
            "(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) "
            "SELECT tenant_id,'draft-reader',group_id,'run-operator',"
            "application_project_id,1 FROM aep.role_assignments "
            "WHERE tenant_id=%s AND assignment_id='draft-author'",
            (protocol.tenant,),
        )
        assert assigned.rowcount == 1
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='draft-author'",
            (protocol.tenant,),
        )
    permissions = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()["project_permissions"]["permissions"]
    assert "project.agents.read" in permissions
    assert "project.agents.manage" not in permissions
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


def validation_input(saved):
    return {key: saved[key] for key in ("candidate_digest",)} | {
        "expected_revision": saved["revision"]
    }


def test_validation_commits_private_receipt_and_preserves_inert_revision(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    saved, location = created.json(), created.headers["location"]
    custody = protocol.custody.observations()
    before = draft_effects(protocol)
    headers = protocol.headers(protocol.session)
    checked = post(protocol, location + "/validate", validation_input(saved), headers)
    assert checked.status_code == 200
    expected = saved | {
        "state": "draft",
        "blocking_codes": ["configuration_unavailable", "model_authority_unavailable"],
    }
    assert checked.json() == expected and protocol.client.get(location).json() == expected
    retained = protocol.database.observe(
        "SELECT response FROM aep.idempotency_requests WHERE tenant_id=%s AND retry_key=%s",
        (protocol.tenant, headers["Idempotency-Key"]),
    )[0][0]
    assert set(retained) == {"record", "check"} and retained["record"] == expected
    assert retained["check"]["candidate"] is None
    assert retained["check"]["candidate_digest"] == saved["candidate_digest"]
    assert retained["check"]["revision"] == 1
    after = draft_effects(protocol)
    assert after[:2] == before[:2] and after[3:] == before[3:]
    assert after[2][0][0] == before[2][0][0] + 1
    assert protocol.custody.observations() == custody


def test_validation_exact_replay_precedes_successor_cas(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    saved, location = created.json(), created.headers["location"]
    headers, body = protocol.headers(protocol.session), validation_input(saved)
    first = post(protocol, location + "/validate", body, headers)
    assert first.status_code == 200
    revised = post(
        protocol,
        location + "/revisions",
        {"expected_revision": 1, "settings": settings("Successor")},
    )
    assert revised.status_code == 200
    before = draft_effects(protocol)
    retried = post(protocol, location + "/validate", body, headers)
    assert retried.status_code == 200 and retried.json() == first.json()
    assert (
        retried.headers["idempotency-key-expires-at"] == first.headers["idempotency-key-expires-at"]
    )
    assert post(protocol, location + "/validate", body).status_code == 409
    assert (
        post(
            protocol, location + "/validate", validation_input(revised.json()), headers
        ).status_code
        == 409
    )
    assert protocol.client.get(location).json() == revised.json()
    assert draft_effects(protocol) == before


def test_validation_concurrent_retry_and_revision_keep_original_or_successor(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    saved, location = created.json(), created.headers["location"]
    headers, body = protocol.headers(protocol.session), validation_input(saved)
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(lambda _: post(protocol, location + "/validate", body, headers), range(2))
        )
    assert [row.status_code for row in responses] == [200, 200]
    assert responses[0].json() == responses[1].json()
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND operation='validate_project_agent'",
        (protocol.tenant,),
    ) == [(1,)]
    with ThreadPoolExecutor(max_workers=2) as executor:
        checking = executor.submit(post, protocol, location + "/validate", body)
        revising = executor.submit(
            post,
            protocol,
            location + "/revisions",
            {"expected_revision": 1, "settings": settings("Concurrent successor")},
        )
        checked, revised = checking.result(timeout=10), revising.result(timeout=10)
    assert checked.status_code in {200, 409} and revised.status_code == 200
    assert protocol.client.get(location).json() == revised.json()
    assert revised.json()["revision"] == 2 and revised.json()["active_revision"] is None


def test_validation_replay_requires_current_authority(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location, body = created.headers["location"], validation_input(created.json())
    headers = protocol.headers(protocol.session)
    assert post(protocol, location + "/validate", body, headers).status_code == 200
    before = draft_effects(protocol)
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='draft-author'",
            (protocol.tenant,),
        )
    assert post(protocol, location + "/validate", body, headers).status_code == 403
    assert draft_effects(protocol) == before


def test_validation_receipt_failure_rolls_back_diagnostics(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location, body = created.headers["location"], validation_input(created.json())
    before = draft_effects(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_validation_receipt() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.operation='validate_project_agent' THEN RAISE EXCEPTION 'fixture receipt denial'; END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_validation_receipt BEFORE INSERT ON aep.idempotency_requests FOR EACH ROW EXECUTE FUNCTION aep.reject_validation_receipt()"
        )
    try:
        response = post(protocol, location + "/validate", body)
        assert response.status_code == 500
        assert protocol.client.get(location).json() == created.json()
        assert draft_effects(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_validation_receipt ON aep.idempotency_requests")
            db.execute("DROP FUNCTION aep.reject_validation_receipt()")


def test_validation_keeps_active_predecessor_and_forced_scope(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location = created.headers["location"]
    # Synthetic predecessor is setup for preservation, not activation proof.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute(
            "UPDATE aep.agent_definition_heads SET state='active',active_revision=1 WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
    assert (
        post(protocol, location + "/validate", validation_input(created.json())).status_code == 409
    )
    revised = post(
        protocol,
        location + "/revisions",
        {"expected_revision": 1, "settings": settings("Replacement")},
    )
    assert revised.status_code == 200
    checked = post(protocol, location + "/validate", validation_input(revised.json()))
    assert checked.status_code == 200 and checked.json()["active_revision"] == 1
    assert (
        checked.json()["revision"] == 2 and checked.json()["settings"] == revised.json()["settings"]
    )
    for tenant, project in (
        (protocol.other_tenant, protocol.project),
        (protocol.tenant, "foreign-project"),
    ):
        with protocol.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
            db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
            assert (
                db.execute(
                    "SELECT revision FROM aep.agent_definition_heads WHERE agent_definition_id=%s",
                    (created.json()["agent_definition_id"],),
                ).fetchall()
                == []
            )
            assert (
                db.execute(
                    "UPDATE aep.agent_definition_heads SET state='validated' WHERE agent_definition_id=%s",
                    (created.json()["agent_definition_id"],),
                ).rowcount
                == 0
            )


def shorten_session_lease(protocol):
    """Fixture setup keeps idle evidence valid within the shortened lease."""
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        rows = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '2 seconds' WHERE tenant_id=%s RETURNING expires_at",
            (protocol.tenant,),
        ).fetchall()
        assert len(rows) == 1
        expiry = rows[0][0]
        assert db.execute(
            "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s "
            "RETURNING idle_expires_at",
            (expiry, protocol.tenant),
        ).fetchall() == [(expiry,)]
    return expiry


def test_validation_head_wait_rechecks_expiry_without_writes(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location, body = created.headers["location"], validation_input(created.json())
    before = draft_effects(protocol)
    expiry = shorten_session_lease(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect(runtime=True) as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            blocker.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
            blocker.execute(
                "SELECT revision FROM aep.agent_definition_heads WHERE agent_definition_id=%s FOR UPDATE",
                (created.json()["agent_definition_id"],),
            ).fetchone()
            pending = executor.submit(post, protocol, location + "/validate", body)
            try:
                deadline = time.monotonic() + 5
                while not protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline, "Validation did not reach the held head"
                    time.sleep(0.01)
                while not protocol.database.observe("SELECT clock_timestamp()>=%s", (expiry,))[0][
                    0
                ]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
            finally:
                blocker.rollback()
        response = pending.result(timeout=5)
    assert response.status_code == 401
    assert draft_effects(protocol) == before


def activation_table_snapshot(protocol, table):
    return activation_observed_table_snapshot(protocol.database.observe, table)


def activation_observed_table_snapshot(observe, table):
    quoted = '"' + table.replace('"', '""') + '"'
    rows = observe(f"SELECT to_jsonb(t) FROM aep.{quoted} AS t ORDER BY to_jsonb(t)::text")
    return len(rows), hashlib.sha256(canonical_json([r[0] for r in rows])).hexdigest()


def activation_snapshot(protocol):
    """Content-free equality over existing application tables, not future owners."""
    with protocol.database.observation_session() as observe:
        tables = observe(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='aep' AND table_type='BASE TABLE' ORDER BY table_name"
        )
        snapshot = {
            table: activation_observed_table_snapshot(observe, table) for (table,) in tables
        }
    return snapshot, protocol.custody.observations()


@pytest.mark.parametrize("checked", [False, True])
def test_activation_denial_preserves_draft_check_and_original_key(protocol, checked):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location, body = created.headers["location"], validation_input(created.json())
    if checked:
        assert post(protocol, location + "/validate", body).status_code == 200
    saved = protocol.client.get(location).json()
    headers = protocol.headers(protocol.session)
    before = activation_snapshot(protocol)
    for _ in range(2):
        response = post(protocol, location + "/activate", body, headers)
        assert response.status_code == 409
        assert "idempotency-key-expires-at" not in response.headers
        assert protocol.client.get(location).json() == saved
    assert activation_snapshot(protocol) == before
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s "
        "AND operation='activate_project_agent'",
        (protocol.tenant,),
    ) == [(0,)]


def test_activation_saved_validated_and_active_predecessor_are_not_authority(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location = created.headers["location"]
    # Declared synthetic active predecessor, before the denial-only window.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute(
            "UPDATE aep.agent_definition_heads SET state='active',active_revision=1 "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
    revised = post(
        protocol,
        location + "/revisions",
        {"expected_revision": 1, "settings": settings("Unqualified replacement")},
    )
    assert revised.status_code == 200
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute(
            "UPDATE aep.agent_definition_heads SET state='validated',blocking_codes='[]' "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
    saved = protocol.client.get(location).json()
    assert saved["state"] == "validated" and saved["active_revision"] == 1
    before = activation_snapshot(protocol)
    assert post(protocol, location + "/activate", validation_input(saved)).status_code == 409
    assert protocol.client.get(location).json() == saved
    assert activation_snapshot(protocol) == before


def test_activation_exact_input_scope_and_request_protection(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location, body = created.headers["location"], validation_input(created.json())
    before = activation_snapshot(protocol)
    for value, expected in [
        (body | {"expected_revision": 2}, 409),
        (body | {"expected_revision": 1.0}, 422),
        (body | {"expected_revision": True}, 422),
        (body | {"candidate_digest": "b" * 64}, 409),
        (body | {"candidate_digest": "a" * 64 + "\n"}, 422),
        (body | {"client_request_id": "not-accepted"}, 422),
    ]:
        assert post(protocol, location + "/activate", value).status_code == expected
    for name, value, expected in [
        ("Origin", "https://foreign.invalid", 403),
        ("X-CSRF-Token", "wrong", 403),
        ("X-AEP-Contract-Identity", "0" * 64, 409),
        ("Idempotency-Key", "not.valid.key-123", 400),
    ]:
        headers = protocol.headers(protocol.session) | {name: value}
        assert post(protocol, location + "/activate", body, headers).status_code == expected
    assert post(protocol, location + "/activate?unexpected=1", body).status_code == 400
    assert post(protocol, protocol.base + "/missing/activate", body).status_code == 404
    for foreign in [
        location.replace(protocol.project, "foreign"),
        location.replace(protocol.tenant, protocol.other_tenant),
    ]:
        assert post(protocol, foreign + "/activate", body).status_code == 404
    assert activation_snapshot(protocol) == before


@pytest.mark.parametrize("denial", ["permission", "suspension"])
def test_activation_repeat_rechecks_current_content_authority(protocol, denial):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location, body = created.headers["location"], validation_input(created.json())
    headers = protocol.headers(protocol.session)
    assert post(protocol, location + "/activate", body, headers).status_code == 409
    # Authority setup is outside the independently baselined rejection window.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        if denial == "permission":
            db.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s "
                "AND assignment_id='draft-author'",
                (protocol.tenant,),
            )
        else:
            db.execute(
                "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',%s) "
                "WHERE tenant_id=%s AND application_project_id=%s",
                (Jsonb("suspended"), protocol.tenant, protocol.project),
            )
    before = activation_snapshot(protocol)
    assert post(protocol, location + "/activate", body, headers).status_code == 403
    assert activation_snapshot(protocol) == before


def test_activation_concurrent_rejected_retries_do_not_create_receipts(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location, body = created.headers["location"], validation_input(created.json())
    headers, before = protocol.headers(protocol.session), activation_snapshot(protocol)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(lambda _: post(protocol, location + "/activate", body, headers), range(2))
        )
    assert [result.status_code for result in results] == [409, 409]
    assert activation_snapshot(protocol) == before


@pytest.mark.parametrize("lock", ["receipt", "head"])
def test_activation_wait_rechecks_expiry_before_refusal(protocol, lock):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    location, body = created.headers["location"], validation_input(created.json())
    headers = protocol.headers(protocol.session)
    before = activation_snapshot(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect(runtime=True) as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            blocker.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
            if lock == "head":
                blocker.execute(
                    "SELECT revision FROM aep.agent_definition_heads "
                    "WHERE agent_definition_id=%s FOR UPDATE",
                    (created.json()["agent_definition_id"],),
                ).fetchone()
            else:
                scope = (
                    protocol.tenant,
                    protocol.session["principal_id"],
                    "activate_project_agent",
                    location + "/activate",
                    headers["Idempotency-Key"],
                )
                blocker.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
                )
            # Keep the whole-state scan outside the short lease. Only the
            # declared fixture deadline updates change these two baselines.
            expiry = shorten_session_lease(protocol)
            for table in ("sessions", "session_activity"):
                before[0][table] = activation_table_snapshot(protocol, table)
            pending = executor.submit(post, protocol, location + "/activate", body, headers)
            try:
                deadline = time.monotonic() + 5
                while not protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline, "Activation did not reach the held lock"
                    time.sleep(0.01)
                while not protocol.database.observe("SELECT clock_timestamp()>=%s", (expiry,))[0][
                    0
                ]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
            finally:
                blocker.rollback()
        response = pending.result(timeout=5)
    assert response.status_code == 401
    assert activation_snapshot(protocol) == before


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


def check_waiting_draft_command(protocol, expected_revision, command):
    saved = post(protocol, protocol.base, {"settings": settings()})
    identity, location = saved.json()["agent_definition_id"], saved.headers["location"]
    saved_revision, release = Event(), Event()
    writer_pid, waiter_pid = Queue(), Queue()
    domain = Domain(None, ContractRegistry(), b"d" * 32, {}, "fixture")
    replacement = settings("Replacement")
    observed_heads = []

    class ObservedDrafts(AgentDrafts):
        @staticmethod
        def record(row):
            record = AgentDrafts.record(row)
            observed_heads.append(copy.deepcopy(record))
            return record

    def write(waiting):
        value = (
            {
                "expected_revision": expected_revision,
                "candidate_digest": hashlib.sha256(
                    canonical_json(replacement if expected_revision == 2 else settings())
                ).hexdigest(),
            }
            if waiting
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
                (waiter_pid if waiting else writer_pid).put(db.info.backend_pid)
                service_type = ObservedDrafts if waiting and command != "disable" else AgentDrafts
                service = service_type(db, domain, protocol.session, protocol.project)

                def produce(_):
                    if not waiting:
                        return service.save(value, identity)
                    if command == "validate":
                        return service.validate(value, identity, None, lambda: None)
                    if command == "activate":
                        return service.refuse_activation(value, identity, None, lambda: None)
                    return service.disable(value, identity, lambda: None)

                result = domain.admitted(
                    db,
                    protocol.session,
                    uuid.uuid4().hex,
                    command + "_project_agent" if waiting else "revise_project_agent",
                    location + ("/" + command if waiting else "/revisions"),
                    value,
                    produce,
                )
                if not waiting:
                    # Only delay commit after product writes; never synthesize the revision.
                    saved_revision.set()
                    assert release.wait(10), "Fixture commit gate was not released"
                record = result[1]["record"] if waiting and command == "validate" else result[1]
                return result[0], record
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
                assert time.monotonic() < deadline, "Draft command did not wait on the writer"
                time.sleep(0.01)
            assert protocol.database.observe(
                "SELECT revision FROM aep.agent_definition_heads WHERE tenant_id=%s",
                (protocol.tenant,),
            ) == [(1,)]
        finally:
            release.set()
        assert first.result(timeout=5)[0] == 200
        status, record = second.result(timeout=5)
    if command != "disable":
        # Observe the real conversion result without substituting rows or policy.
        # A generic activation 409 alone cannot prove which head was consumed.
        assert len(observed_heads) == 1
        assert observed_heads[0]["revision"] == 2
        assert observed_heads[0]["settings"] == replacement
        assert (
            observed_heads[0]["candidate_digest"]
            == hashlib.sha256(canonical_json(replacement)).hexdigest()
        )
    assert status == (409 if expected_revision == 1 or command == "activate" else 200)
    if record is not None:
        assert record["revision"] == 2 and record["settings"] == replacement
        assert record["state"] == ("disabled" if command == "disable" else "draft")
        assert record["active_revision"] is None
    assert protocol.database.observe(
        "SELECT revision,state FROM aep.agent_definition_heads WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(2, "disabled" if command == "disable" and expected_revision == 2 else "draft")]


@pytest.mark.parametrize("expected_revision", [1, 2])
def test_waiting_disable_uses_committed_head(protocol, expected_revision):
    check_waiting_draft_command(protocol, expected_revision, "disable")


@pytest.mark.parametrize("command", ["validate", "activate"])
@pytest.mark.parametrize("expected_revision", [1, 2])
def test_waiting_validation_and_activation_use_committed_head(protocol, expected_revision, command):
    check_waiting_draft_command(protocol, expected_revision, command)
