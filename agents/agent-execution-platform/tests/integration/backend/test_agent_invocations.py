"""Ordinary M70 delivery and authenticated HTTPS custody; no activation or model work.

Fixture roles, local TLS/OIDC, short session horizons and denial controls are
setup. The product alone creates originals, heads, receipts and transitions.
"""

import copy
import json
import pickle
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from importlib import import_module
from threading import Event

import pytest
from fastapi import HTTPException
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb
from starlette.requests import Request
from tests.fixtures.duty_assignments import post as assignment_post
from tests.fixtures.duty_assignments import protocol as assignment_protocol
from tests.fixtures.duty_policy import DutyDatabase
from tests.fixtures.duty_policy import authority as duty_authority
from tests.fixtures.duty_policy import body as policy_body
from tests.fixtures.duty_policy import post as policy_post
from tests.integration.backend.test_agent_drafts import settings
from tests.integration.backend.test_domain_enrollment_forward import (
    binding,
    ledger,
    prepare_predecessor,
)

from ai_support.agents.invocation_records import AgentInvocationOriginal, InvocationError
from ai_support.agents.invocations import (
    InvocationRoutes,
    admit_invocation,
    cancel_disabled_invocations,
    read_current_invocation,
)
from ai_support.agents.service import AgentDrafts
from ai_support.contracts import canonical_json
from ai_support.db.domain_migrations import migrate_domain
from ai_support.db.migration_inventory import application_inventory
from ai_support.db.resource_control_predecessor_schema import verify_migration_catalog
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import COOKIE
from ai_support.security import digest

pytestmark = pytest.mark.local_network


class InvocationDatabase(DutyDatabase):
    """Build the exact historical M70 catalog before any invocation trial."""

    def __init__(self):
        super().__init__(migrate_schemas=False)

    def _start(self):
        super()._start()
        # Ordinary migration now advances to M71. Keep the M70 reader fixture
        # on its registered prefix, without modifying the production runner.
        for domain in ("knowledge_db", "memory_db"):
            prepare_predecessor(self, domain)
            with self.connect(domain) as db:
                migrate_domain(db, ledger(self, domain), binding(self, domain))
        prepare_predecessor(self, "application_db")
        selected = self.bindings["application"]
        suffix = application_inventory()[66:70]
        assert [unit.version for unit in suffix] == [67, 68, 69, 70]
        with self.connect() as db:
            db.execute("SET LOCAL search_path=pg_catalog")
            for unit in suffix:
                module, name = unit.entrypoint.split(":")
                getattr(import_module(module), name)(
                    db, ledger(self, "application_db"), selected["runtime_role"]
                )
            verify_migration_catalog(db, selected)
        assert self.observe("SELECT version FROM aep.application_migrations ORDER BY version") == [
            (v,) for v in range(1, 71)
        ]
        assert self.observe("SELECT count(*) FROM aep.duty_policy_originals") == [(0,)]
        assert self.observe("SELECT count(*) FROM aep.duty_policy_heads") == [(0,)]
        self.predecessor = self.observe("SELECT max(version) FROM aep.application_migrations")[0][0]
        assert self.predecessor == 70
        with self.connect() as db:
            # Disposable independent read-only observation, never product authority.
            db.execute(
                "GRANT SELECT ON aep.agent_invocation_originals,aep.agent_invocation_heads TO aep_fixture_observer"
            )
        self.observe_custody("ordinary-invocation-m70", ordinary_version=self.predecessor)
        return self


@pytest.fixture(scope="module")
def database():
    owner = InvocationDatabase()
    with owner:
        yield owner
    assert owner.container_id is None and not owner.volume_ids and owner.temporary is None


@pytest.fixture
def protocol(database):
    with assignment_protocol(database) as trial:
        assigned = assignment_post(trial)
        assert assigned.status_code == 200, assigned.text
        trial.assignment = assigned.json()
        trial.activation_url = (
            trial.agent_base + "/" + trial.root["agent_definition_id"] + "/activate"
        )
        yield trial


def request_body(trial):
    return {
        "expected_revision": trial.root["revision"],
        "candidate_digest": trial.root["candidate_digest"],
    }


def activate(trial, *, value=None, headers=None, browser=None, session=None):
    return (browser or trial.client).post(
        trial.activation_url,
        json=request_body(trial) if value is None else value,
        headers=trial.headers(session or trial.session) if headers is None else headers,
    )


def state(trial):
    return trial.database.observe(
        "SELECT agent_definition_id,revision,active_revision,state,blocking_codes FROM aep.agent_definition_heads WHERE tenant_id=%s ORDER BY agent_definition_id",
        (trial.tenant,),
    )


def counts(trial):
    return tuple(
        trial.database.observe(
            "SELECT count(*) FROM aep." + name + " WHERE tenant_id=%s", (trial.tenant,)
        )[0][0]
        for name in ("agent_invocation_originals", "agent_invocation_heads", "idempotency_requests")
    )


def original(trial, invocation_id):
    (raw,) = trial.database.observe(
        "SELECT original_bytes FROM aep.agent_invocation_originals WHERE tenant_id=%s AND invocation_id=%s",
        (trial.tenant, invocation_id),
    )[0]
    return AgentInvocationOriginal(bytes(raw))


@contextmanager
def current(trial, *, cancel_event=None):
    with duty_authority(trial) as duty:
        owner = InvocationRoutes(
            duty.domain, trial.origin, Event() if cancel_event is None else cancel_event
        )
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": trial.activation_url,
                "query_string": b"",
                "headers": [
                    (b"cookie", (COOKIE + "=" + trial.client.cookies.get(COOKIE)).encode())
                ],
            }
        )
        with owner._context(request, trial.tenant, trial.project, mutation=False) as (actual, _):
            yield actual


def test_actual_authenticated_pending_read_replay_and_unchanged_active_state(protocol):
    from tests.integration.backend.test_agent_drafts import activation_snapshot

    snapshot, outbound = activation_snapshot(protocol)
    before, effects = state(protocol), counts(protocol)
    headers = protocol.headers(protocol.session)
    response = activate(protocol, headers=headers)
    assert response.status_code == 202, response.text
    value = response.json()
    assert set(value) == {
        "schema_version",
        "invocation_id",
        "agent_definition_id",
        "revision",
        "candidate_digest",
        "state",
        "expires_at",
    }
    assert value["state"] == "pending" and value["revision"] == 1
    saved = original(protocol, value["invocation_id"])
    assert saved.receipt == value and saved.request_bytes == canonical_json(request_body(protocol))
    assert saved.record["human"]["principal_id"] == protocol.person
    assert saved.record["root"]["author_principal_id"] == protocol.root_session["principal_id"]
    assert saved.record["reviewer"]["author_principal_id"] == protocol.duty_session["principal_id"]
    read = protocol.client.get(response.headers["location"])
    assert read.status_code == 200 and read.json()["receipt"] == value
    assert read.json()["head"]["state"] == "pending"
    assert "session_hash" not in read.text and "original_sha256" not in read.text
    replay = activate(protocol, headers=headers)
    assert replay.status_code == 202 and replay.content == response.content
    assert (
        replay.headers["idempotency-key-expires-at"]
        == response.headers["idempotency-key-expires-at"]
    )
    assert state(protocol) == before and counts(protocol) == (
        effects[0] + 1,
        effects[1] + 1,
        effects[2] + 1,
    )
    with current(protocol) as owner:
        assert (
            read_current_invocation(owner, value["invocation_id"]).canonical_bytes
            == saved.canonical_bytes
        )
        with pytest.raises(TypeError):
            pickle.dumps(owner)
    with pytest.raises((InvocationError, ValueError)):
        owner.fresh()
    assert protocol.database.observe("SELECT max(version) FROM aep.application_migrations") == [
        (70,)
    ]
    after, after_outbound = activation_snapshot(protocol)
    assert {key for key in snapshot if snapshot[key] != after[key]} == {
        "agent_invocation_originals",
        "agent_invocation_heads",
        "idempotency_requests",
    }
    assert outbound == after_outbound


@pytest.mark.parametrize("same_key", [True, False])
def test_competing_requests_have_one_pending_original(protocol, same_key):
    headers = [protocol.headers(protocol.session), protocol.headers(protocol.session)]
    if same_key:
        headers[1] = headers[0]
    before = counts(protocol)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda h: activate(protocol, headers=h), headers))
    assert sorted(result.status_code for result in results) == (
        [202, 202] if same_key else [202, 409]
    )
    if same_key:
        assert results[0].json() == results[1].json()
    assert counts(protocol) == (before[0] + 1, before[1] + 1, before[2] + 1)


@pytest.mark.parametrize(
    "kind,status", [("origin", 403), ("csrf", 403), ("identity", 409), ("key", 400), ("float", 422)]
)
def test_request_guards_leave_no_invocation(protocol, kind, status):
    headers = protocol.headers(protocol.session)
    value = request_body(protocol)
    if kind == "origin":
        headers["Origin"] = "https://foreign.invalid"
    if kind == "csrf":
        headers["X-CSRF-Token"] = "wrong"
    if kind == "identity":
        headers["X-AEP-Contract-Identity"] = "f" * 64
    if kind == "key":
        headers["Idempotency-Key"] = "short"
    if kind == "float":
        value["expected_revision"] = 1.0
    before = counts(protocol), state(protocol)
    assert activate(protocol, value=value, headers=headers).status_code == status
    assert (counts(protocol), state(protocol)) == before


def test_absent_foreign_scope_read_is_not_found(protocol):
    result = activate(protocol)
    assert result.status_code == 202
    location = result.headers["location"]
    for wrong in (
        location.replace(
            protocol.root["agent_definition_id"], protocol.reviewer["agent_definition_id"]
        ),
        location.rsplit("/", 1)[0] + "/absent",
        location.replace(protocol.tenant, "foreign-tenant"),
    ):
        assert protocol.client.get(wrong).status_code == 404


@pytest.mark.parametrize("slot", ["root", "reviewer", "verifier"])
def test_disable_any_selected_definition_atomically_cancels(protocol, slot):
    headers = protocol.headers(protocol.session)
    admitted = activate(protocol, headers=headers)
    assert admitted.status_code == 202, admitted.text
    record = getattr(protocol, slot)
    result = protocol.client.post(
        protocol.agent_base + "/" + record["agent_definition_id"] + "/disable",
        json={
            "expected_revision": record["revision"],
            "candidate_digest": record["candidate_digest"],
        },
        headers=protocol.headers(protocol.session),
    )
    assert result.status_code == 200, result.text
    read = protocol.client.get(admitted.headers["location"])
    assert read.status_code == 200
    assert (
        read.json()["head"]["revision"],
        read.json()["head"]["state"],
        read.json()["head"]["cancellation_generation"],
    ) == (2, "canceled", 1)
    replay = activate(protocol, headers=headers)
    assert replay.status_code == 202 and replay.json() == admitted.json()
    with current(protocol) as owner, pytest.raises((ValueError, HTTPException)):
        read_current_invocation(owner, admitted.json()["invocation_id"])
    assert all(row[2] is None for row in state(protocol))


def test_expiry_read_has_no_write_and_replacement_has_no_renewal(protocol):
    session_hash = digest(protocol.root_browser.cookies.get(COOKIE))
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        expiry = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '3 seconds' WHERE tenant_id=%s AND session_hash=%s RETURNING expires_at",
            (protocol.tenant, session_hash),
        ).fetchone()[0]
        db.execute(
            "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s AND session_hash=%s",
            (expiry, protocol.tenant, session_hash),
        )
    admitted = activate(protocol, browser=protocol.root_browser, session=protocol.root_session)
    assert admitted.status_code == 202, admitted.text
    saved = original(protocol, admitted.json()["invocation_id"])
    assert saved.record["expires_at"] == saved.record["human"]["original_session_expires_at"]
    time.sleep(3.2)
    read = protocol.client.get(admitted.headers["location"])
    assert read.status_code == 200 and read.json()["head"]["state"] == "pending"
    replacement = activate(protocol)
    assert replacement.status_code == 202, replacement.text
    assert replacement.json()["invocation_id"] != admitted.json()["invocation_id"]
    read = protocol.client.get(admitted.headers["location"])
    assert read.json()["receipt"] == admitted.json() and read.json()["head"]["state"] == "expired"
    assert (
        original(protocol, admitted.json()["invocation_id"]).canonical_bytes
        == saved.canonical_bytes
    )


@pytest.mark.parametrize("kind", ["root", "reviewer", "verifier", "assignment", "policy"])
def test_changes_do_not_retarget_current_original_but_http_replays(protocol, kind):
    headers = protocol.headers(protocol.session)
    admitted = activate(protocol, headers=headers)
    assert admitted.status_code == 202, admitted.text
    saved = original(protocol, admitted.json()["invocation_id"])
    if kind in {"root", "reviewer", "verifier"}:
        selected = getattr(protocol, kind)
        result = protocol.client.post(
            protocol.agent_base + "/" + selected["agent_definition_id"] + "/revisions",
            json={
                "expected_revision": selected["revision"],
                "settings": settings("Changed " + kind),
            },
            headers=protocol.headers(protocol.session),
        )
        assert result.status_code == 200, result.text
    elif kind == "assignment":
        from tests.fixtures.duty_assignments import body

        assert assignment_post(protocol, body(protocol, 1)).status_code == 200
    else:
        assert policy_post(protocol, policy_body("withdraw")).status_code == 200
    replay = activate(protocol, headers=headers)
    assert replay.status_code == 202 and replay.json() == admitted.json()
    with current(protocol) as owner, pytest.raises((ValueError, HTTPException)):
        read_current_invocation(owner, admitted.json()["invocation_id"])
    assert (
        original(protocol, admitted.json()["invocation_id"]).canonical_bytes
        == saved.canonical_bytes
    )


@pytest.mark.parametrize("operation", ["replay", "read"])
def test_current_permission_denial_precedes_historical_lookup(protocol, operation):
    headers = protocol.headers(protocol.session)
    admitted = activate(protocol, headers=headers)
    assert admitted.status_code == 202
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id='project-agent-administrator'",
            (protocol.tenant,),
        )
    before = counts(protocol)
    response = (
        activate(protocol, headers=headers)
        if operation == "replay"
        else protocol.client.get(admitted.headers["location"])
    )
    assert response.status_code == 403, response.text
    assert counts(protocol) == before


@pytest.mark.parametrize(
    "kind",
    [
        "original_update",
        "original_delete",
        "early_expiry",
        "fabricated_applied",
        "skip_cancellation",
    ],
)
def test_direct_sql_refuses_invalid_transitions_and_preserves_original(protocol, kind):
    admitted = activate(protocol)
    assert admitted.status_code == 202, admitted.text
    identity = admitted.json()["invocation_id"]
    before = original(protocol, identity).canonical_bytes
    with (
        pytest.raises((CheckViolation, InsufficientPrivilege)),
        protocol.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=protocol.tenant,
            principal_id=protocol.person,
            application_project_id=protocol.project,
        ),
    ):
        if kind == "original_update":
            db.execute(
                "UPDATE aep.agent_invocation_originals SET original_bytes=original_bytes WHERE invocation_id=%s",
                (identity,),
            )
        elif kind == "original_delete":
            db.execute(
                "DELETE FROM aep.agent_invocation_originals WHERE invocation_id=%s", (identity,)
            )
        elif kind == "skip_cancellation":
            db.execute(
                "UPDATE aep.agent_definition_heads SET state='disabled',active_revision=NULL WHERE agent_definition_id=%s",
                (protocol.root["agent_definition_id"],),
            )
        else:
            db.execute(
                "UPDATE aep.agent_invocation_heads SET revision=2,state=%s,updated_at=clock_timestamp() WHERE invocation_id=%s",
                ("expired" if kind == "early_expiry" else "applied", identity),
            )
    assert original(protocol, identity).canonical_bytes == before
    assert protocol.client.get(admitted.headers["location"]).json()["head"]["state"] == "pending"


def test_force_rls_and_foreign_scope_are_closed(protocol):
    admitted = activate(protocol)
    assert admitted.status_code == 202
    for runtime in (False, True):
        with (
            protocol.database.connect(runtime=runtime) as db,
            tenant_transaction(
                db, tenant_id="foreign", principal_id="foreign", application_project_id="foreign"
            ),
        ):
            assert (
                db.execute("SELECT invocation_id FROM aep.agent_invocation_originals").fetchall()
                == []
            )
            assert (
                db.execute("SELECT invocation_id FROM aep.agent_invocation_heads").fetchall() == []
            )
    assert protocol.database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid IN ('aep.agent_invocation_originals'::regclass,'aep.agent_invocation_heads'::regclass)"
    ) == [(True, True), (True, True)]


def test_concrete_owner_preserves_private_diagnostics(protocol):
    """Direct actual owner diagnosis; retain classifications without secret rows."""
    import traceback

    with duty_authority(protocol) as duty:
        owner = InvocationRoutes(duty.domain, protocol.origin, Event())
        headers = protocol.headers(protocol.session)
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "scheme": "https",
                "server": ("fixture.invalid", 443),
                "path": protocol.activation_url,
                "query_string": b"",
                "headers": [
                    (key.lower().encode(), value.encode()) for key, value in headers.items()
                ]
                + [(b"cookie", (COOKIE + "=" + protocol.client.cookies.get(COOKIE)).encode())],
            }
        )
        detail = None
        try:
            result = owner.activate(
                request,
                protocol.tenant,
                protocol.project,
                protocol.root["agent_definition_id"],
                request_body(protocol),
            )
        except Exception as error:
            diag = getattr(error, "diag", None)
            detail = {
                "type": type(error).__name__,
                "sqlstate": getattr(error, "sqlstate", None),
                "constraint": getattr(diag, "constraint_name", None),
                "message": getattr(diag, "message_primary", None),
                "frames": [
                    (frame.filename.rsplit("/", 1)[-1], frame.name, frame.lineno)
                    for frame in traceback.extract_tb(error.__traceback__)
                ],
            }
        if detail is not None:
            pytest.fail(json.dumps(detail), pytrace=False)
        assert result[0] == 202


def insert_original(db, value, raw):
    import base64

    return db.execute(
        "INSERT INTO aep.agent_invocation_originals(tenant_id,application_project_id,invocation_id,canonical_target,original_bytes,original_sha256,record,request_bytes,created_at,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            value["tenant_id"],
            value["application_project_id"],
            value["invocation_id"],
            value["canonical_target"],
            raw,
            value["original_sha256"],
            Jsonb(value),
            base64.b64decode(value["request_bytes"]["data"]),
            value["created_at"],
            value["expires_at"],
        ),
    )


@pytest.mark.parametrize("kind", ["identity", "extra", "noncanonical", "float", "bool", "digest"])
def test_direct_original_guard_with_valid_insert_control(protocol, kind):
    import hashlib
    import uuid

    admitted = activate(protocol)
    assert admitted.status_code == 202
    value = original(protocol, admitted.json()["invocation_id"]).record
    value["invocation_id"] = uuid.uuid4().hex

    def repin():
        value["original_sha256"] = hashlib.sha256(
            canonical_json({k: v for k, v in value.items() if k != "original_sha256"})
        ).hexdigest()
        return canonical_json(value)

    raw = repin()
    with (
        protocol.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=protocol.tenant,
            principal_id=protocol.person,
            application_project_id=protocol.project,
        ),
    ):
        with db.transaction(force_rollback=True):
            assert insert_original(db, value, raw).rowcount == 1
        if kind == "identity":
            value["server_contract_identity_sha256"] = "f" * 64
        elif kind == "extra":
            value["extra"] = True
        elif kind == "float":
            value["schema_version"] = 1.0
        elif kind == "bool":
            value["schema_version"] = True
        raw = repin()
        if kind == "noncanonical":
            raw = json.dumps(value, sort_keys=True).encode()
        if kind == "float":
            raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        if kind == "digest":
            value["original_sha256"] = "e" * 64
            raw = canonical_json(value)
        with db.transaction(force_rollback=True), pytest.raises(CheckViolation):
            insert_original(db, value, raw)
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.agent_invocation_originals WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(1,)]


@pytest.mark.parametrize("kind", ["helpers", "scorer_selection"])
def test_three_slot_profile_refuses_helpers_and_scorers(protocol, kind):
    from tests.fixtures.duty_assignments import body

    selected = settings("Unsupported profile")
    if kind == "helpers":
        selected[kind] = [
            {
                "slot_id": "extra",
                "agent_definition_id": protocol.verifier["agent_definition_id"],
                "agent_revision": 1,
                "model_selection": None,
                "safeguards": copy.deepcopy(selected["safeguards"]),
                "max_model_calls": 1,
                "max_cost_microunits": 1,
            }
        ]
    else:
        selected[kind] = {
            "configuration_id": "fixture-scorer",
            "adapter_profile_digest": "a" * 64,
            "rubric_revision": "one",
            "evaluation_policy_id": "fixture-policy",
        }
    revised = protocol.root_browser.post(
        protocol.agent_base + "/" + protocol.root["agent_definition_id"] + "/revisions",
        json={"expected_revision": 1, "settings": selected},
        headers=protocol.headers(protocol.root_session),
    )
    assert revised.status_code == 200, revised.text
    protocol.root = revised.json()
    assert assignment_post(protocol, body(protocol, 1)).status_code == 200
    before = counts(protocol), state(protocol)
    assert activate(protocol).status_code == 409
    assert (counts(protocol), state(protocol)) == before


@contextmanager
def command_owner(trial, *, cancel_event=None):
    with duty_authority(trial) as duty:
        owner = InvocationRoutes(
            duty.domain, trial.origin, Event() if cancel_event is None else cancel_event
        )
        headers = trial.headers(trial.session)
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "scheme": "https",
                "server": ("fixture.invalid", 443),
                "path": trial.activation_url,
                "query_string": b"",
                "headers": [
                    (key.lower().encode(), value.encode()) for key, value in headers.items()
                ]
                + [(b"cookie", (COOKIE + "=" + trial.client.cookies.get(COOKIE)).encode())],
            }
        )
        with owner._context(request, trial.tenant, trial.project, mutation=True) as (
            authority,
            key,
        ):
            yield authority, key, request


@pytest.mark.parametrize("part", ["head", "receipt"])
def test_missing_atomic_part_rolls_back_original(protocol, part):
    before = counts(protocol), state(protocol)
    with pytest.raises(CheckViolation), command_owner(protocol) as (authority, _, __):
        if part == "head":
            with authority.db.transaction(force_rollback=True):
                saved = admit_invocation(
                    authority, protocol.root["agent_definition_id"], request_body(protocol)
                )
            insert_original(authority.db, saved.record, saved.canonical_bytes)
        else:
            admit_invocation(
                authority, protocol.root["agent_definition_id"], request_body(protocol)
            )
        authority.db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    assert (counts(protocol), state(protocol)) == before


def test_cancellation_after_original_write_rolls_back(protocol):
    event = Event()
    before = counts(protocol), state(protocol)
    with (
        pytest.raises(RuntimeError, match="verification_cancelled"),
        command_owner(protocol, cancel_event=event) as (authority, _, __),
    ):
        admit_invocation(authority, protocol.root["agent_definition_id"], request_body(protocol))
        event.set()
        authority.manage()
    assert (counts(protocol), state(protocol)) == before


@pytest.mark.parametrize("change", ["membership", "principal", "provider", "recovery"])
def test_original_human_changes_refuse_current_consumption(protocol, change):
    admitted = activate(protocol)
    assert admitted.status_code == 202
    before = original(protocol, admitted.json()["invocation_id"]).canonical_bytes
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        if change == "membership":
            db.execute(
                "DELETE FROM aep.group_memberships WHERE tenant_id=%s AND user_id=%s",
                (protocol.tenant, protocol.person),
            )
        elif change == "principal":
            db.execute(
                "UPDATE aep.principals SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s AND principal_id=%s",
                (protocol.tenant, protocol.person),
            )
        elif change == "provider":
            db.execute(
                "UPDATE aep.identity_providers SET state='disabled' WHERE tenant_id=%s",
                (protocol.tenant,),
            )
        else:
            db.execute(
                "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,'{recovery_generation}','\"changed-generation\"'::jsonb) WHERE tenant_id=%s AND principal_id=%s",
                (protocol.tenant, protocol.person),
            )
    with pytest.raises((ValueError, HTTPException)), current(protocol) as authority:
        read_current_invocation(authority, admitted.json()["invocation_id"])
    assert original(protocol, admitted.json()["invocation_id"]).canonical_bytes == before


@pytest.mark.parametrize("disable_first", [False, True])
def test_admission_and_disable_obey_both_lock_arrival_orders(protocol, disable_first):
    from tests.integration.backend.test_duty_assignments import wait_for_lock

    root_id = protocol.root["agent_definition_id"]
    with ThreadPoolExecutor(max_workers=1) as workers:
        with command_owner(protocol) as (authority, key, request):
            if disable_first:
                service = AgentDrafts(
                    authority.db,
                    authority._duty.domain,
                    authority._duty.context.view,
                    protocol.project,
                )

                def produce(_):
                    result = service.disable(request_body(protocol), root_id, authority.manage)
                    cancel_disabled_invocations(authority, root_id)
                    return result

                authority._duty.domain.admitted(
                    authority.db,
                    authority._duty.context.view,
                    key,
                    "disable_project_agent",
                    request.url.path.removesuffix("activate") + "disable",
                    request_body(protocol),
                    produce,
                    validate_after_lock=authority.manage,
                )
                future = workers.submit(activate, protocol)
            else:

                def produce(_):
                    saved = admit_invocation(authority, root_id, request_body(protocol))
                    return (
                        202,
                        saved.receipt,
                        request.url.path.removesuffix("/activate")
                        + "/activation-invocations/"
                        + saved.record["invocation_id"],
                    )

                authority._duty.domain.admitted(
                    authority.db,
                    authority._duty.context.view,
                    key,
                    "activate_project_agent",
                    request.url.path,
                    request_body(protocol),
                    produce,
                    validate_after_lock=authority.manage,
                )
                future = workers.submit(
                    protocol.client.post,
                    protocol.agent_base + "/" + root_id + "/disable",
                    json=request_body(protocol),
                    headers=protocol.headers(protocol.session),
                )
            wait_for_lock(protocol, future)
        assert future.result(timeout=15).status_code == (409 if disable_first else 200)
    assert protocol.database.observe(
        "SELECT state FROM aep.agent_invocation_heads WHERE tenant_id=%s", (protocol.tenant,)
    ) == ([] if disable_first else [("canceled",)])


@pytest.mark.parametrize("denial", ["expiry", "membership"])
def test_actual_admission_rechecks_after_authored_head_wait(protocol, denial):
    from tests.integration.backend.test_duty_assignments import wait_for_lock

    before = counts(protocol), state(protocol)
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            blocker.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
            blocker.execute(
                "SELECT revision FROM aep.agent_definition_heads WHERE tenant_id=%s AND agent_definition_id=%s FOR UPDATE",
                (protocol.tenant, protocol.root["agent_definition_id"]),
            )
            if denial == "expiry":
                with protocol.database.connect() as setup:
                    setup.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
                    expiry = setup.execute(
                        "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' WHERE tenant_id=%s AND principal_id=%s RETURNING expires_at",
                        (protocol.tenant, protocol.root_session["principal_id"]),
                    ).fetchone()[0]
                    setup.execute(
                        "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s AND session_hash=%s",
                        (
                            expiry,
                            protocol.tenant,
                            digest(protocol.root_browser.cookies.get(COOKIE)),
                        ),
                    )
            future = (
                workers.submit(
                    activate, protocol, browser=protocol.root_browser, session=protocol.root_session
                )
                if denial == "expiry"
                else workers.submit(activate, protocol)
            )
            wait_for_lock(protocol, future)
            if denial == "expiry":
                time.sleep(1.1)
            else:
                # Explicit denial fault injection bypasses the normal tenant
                # writer lock; it cannot count as authorization-writer proof.
                with protocol.database.connect() as injection:
                    injection.execute(
                        "SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,)
                    )
                    injection.execute(
                        "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id='project-agent-administrator'",
                        (protocol.tenant,),
                    )
        assert future.result(timeout=15).status_code == (401 if denial == "expiry" else 409)
    assert (counts(protocol), state(protocol)) == before


def test_terminal_head_rejects_second_transition(protocol):
    admitted = activate(protocol)
    assert admitted.status_code == 202
    response = protocol.client.post(
        protocol.agent_base + "/" + protocol.root["agent_definition_id"] + "/disable",
        json=request_body(protocol),
        headers=protocol.headers(protocol.session),
    )
    assert response.status_code == 200
    before = protocol.client.get(admitted.headers["location"]).json()
    with (
        pytest.raises(CheckViolation),
        protocol.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=protocol.tenant,
            principal_id=protocol.person,
            application_project_id=protocol.project,
        ),
    ):
        db.execute(
            "UPDATE aep.agent_invocation_heads SET updated_at=clock_timestamp() WHERE invocation_id=%s",
            (admitted.json()["invocation_id"],),
        )
    assert protocol.client.get(admitted.headers["location"]).json() == before


def test_stored_model_selection_remains_unresolved_configuration(protocol):
    from tests.fixtures.duty_assignments import body

    selected = settings("Configured selection")
    selected["model_selection"] = {
        "configuration_id": "unresolved-configuration",
        "caching": None,
        "settings": {"reasoning_effort": "medium", "temperature": 0.25, "max_output_tokens": 512},
        "settings_capability_digest": None,
    }
    revised = protocol.root_browser.post(
        protocol.agent_base + "/" + protocol.root["agent_definition_id"] + "/revisions",
        json={"expected_revision": 1, "settings": selected},
        headers=protocol.headers(protocol.root_session),
    )
    assert revised.status_code == 200
    protocol.root = revised.json()
    assert assignment_post(protocol, body(protocol, 1)).status_code == 200
    outbound = protocol.custody.observations()
    before = state(protocol)
    assert activate(protocol).status_code == 202
    assert state(protocol) == before and protocol.custody.observations() == outbound


@pytest.mark.parametrize("permission", ["project.agents.read", "project.agents.manage"])
@pytest.mark.parametrize("operation", ["activate", "disable"])
@pytest.mark.parametrize("replay", [False, True])
def test_each_write_permission_is_independently_required_before_replay(
    protocol, permission, operation, replay
):
    import hashlib

    headers = protocol.headers(protocol.session)
    location = protocol.activation_url.removesuffix("activate") + operation
    admitted = None
    if operation == "disable" or replay:
        admitted = activate(protocol, headers=headers if operation == "activate" else None)
        assert admitted.status_code == 202
    if operation == "disable" and replay:
        assert (
            protocol.client.post(location, json=request_body(protocol), headers=headers).status_code
            == 200
        )
    # Declared isolated grant fixture, separate from request authority. Keep the
    # project visible but grant exactly one of the two selected permissions.
    role = {
        "tenant_id": protocol.tenant,
        "role_id": "invocation-one-permission",
        "name": "Invocation permission control",
        "kind": "custom",
        "scope": "project",
        "permissions": ["project.view", permission],
        "revision": 1,
    }
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
        db.execute(
            "INSERT INTO aep.custom_access_roles(tenant_id,role_id,scope,revision,record,page_key) VALUES(%s,%s,'project',1,%s,%s)",
            (
                protocol.tenant,
                role["role_id"],
                Jsonb(role),
                hashlib.sha256(role["role_id"].encode()).digest(),
            ),
        )
        db.execute(
            "INSERT INTO aep.role_assignments(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) VALUES(%s,'invocation-permission-control',%s,%s,%s,1)",
            (protocol.tenant, protocol.group, role["role_id"], protocol.project),
        )
    before = counts(protocol), state(protocol)
    response = protocol.client.post(location, json=request_body(protocol), headers=headers)
    assert response.status_code == 403, response.text
    assert (counts(protocol), state(protocol)) == before
    if admitted is not None:
        assert protocol.client.get(admitted.headers["location"]).status_code == (
            200 if permission == "project.agents.read" else 403
        )
