"""Actual authenticated candidate reads on ordinary M68, without model work.

Local TLS/OIDC, fixture grants and short session horizons are prerequisites.
Only product HTTPS creates definitions, policy, assignment and pending originals.
Negative authority changes are explicitly isolated fixture controls.
"""

import copy
import pickle
import time
from dataclasses import FrozenInstanceError
from threading import Event

import pytest
from fastapi import HTTPException
from psycopg import Connection
from tests.fixtures.duty_assignments import body as assignment_body
from tests.fixtures.duty_assignments import post as assignment_post
from tests.fixtures.duty_assignments import protocol as assignment_protocol
from tests.fixtures.duty_policy import body as policy_body
from tests.fixtures.duty_policy import post as policy_post
from tests.integration.backend.test_agent_drafts import activation_snapshot, settings
from tests.integration.backend.test_agent_invocations import (
    InvocationDatabase,
    activate,
    current,
    original,
)

from ai_support.agents import activation_bindings as bindings
from ai_support.agents.activation_bindings import read_activation_binding_context
from ai_support.agents.specialist_contracts import SpecialistContracts
from ai_support.contracts import canonical_json
from ai_support.domain import COOKIE
from ai_support.security import digest

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    owner = InvocationDatabase()
    with owner:
        yield owner
    assert owner.container_id is None and not owner.volume_ids and owner.temporary is None


@pytest.fixture
def protocol(database):
    with assignment_protocol(database) as trial:
        trial.activation_url = (
            trial.agent_base + "/" + trial.root["agent_definition_id"] + "/activate"
        )
        yield trial


def admit(trial):
    assigned = assignment_post(trial)
    assert assigned.status_code == 200, assigned.text
    response = activate(trial)
    assert response.status_code == 202, response.text
    return response.json()["invocation_id"]


def revise(trial, role, value):
    browser, session = (
        (trial.root_browser, trial.root_session)
        if role == "root"
        else (trial.duty_browser, trial.duty_session)
    )
    selected = getattr(trial, role)
    response = browser.post(
        trial.agent_base + "/" + selected["agent_definition_id"] + "/revisions",
        json={"expected_revision": selected["revision"], "settings": value},
        headers=trial.headers(session),
    )
    assert response.status_code == 200, response.text
    setattr(trial, role, response.json())


def test_current_three_candidates_are_detached_inert_and_transaction_bound(protocol, monkeypatch):
    identity = admit(protocol)
    saved = original(protocol, identity)
    before = activation_snapshot(protocol)
    sql = []
    with current(protocol) as authority:
        execute = Connection.execute

        def observe(connection, query, *args, **kwargs):
            if connection is authority.db:
                sql.append(query)
            return execute(connection, query, *args, **kwargs)

        def forbidden(*args, **kwargs):
            pytest.fail("Active Run binding path was called")

        with monkeypatch.context() as patch:
            patch.setattr(Connection, "execute", observe)
            patch.setattr(SpecialistContracts, "_stored", forbidden)
            patch.setattr(SpecialistContracts, "choose_bindings", forbidden)
            context = read_activation_binding_context(authority, identity)
            assert context.recheck() is context
        assert context.tenant_id == protocol.tenant
        assert context.application_project_id == protocol.project
        assert context.invocation_id == identity
        assert context.expires_at == saved.record["expires_at"]
        assert context._original_bytes == saved.canonical_bytes
        assert [slot.role for slot in context.slots] == ["root", "reviewer", "verifier"]
        assert [slot.purpose for slot in context.slots] == [
            "investigation",
            "review",
            "verification",
        ]
        assert [slot.parent_agent_definition_id for slot in context.slots] == [
            None,
            protocol.root["agent_definition_id"],
            protocol.root["agent_definition_id"],
        ]
        for slot in context.slots:
            assert slot.reference == saved.record[slot.role]
            assert slot.canonical_settings == canonical_json(
                getattr(protocol, slot.role)["settings"]
            )
            assert slot.model_selection is None
            changed = slot.settings
            changed["safeguards"]["max_model_calls"] = 999
            changed["model_selection"] = {"configuration_id": "caller"}
            slot.definition["settings"]["name"] = "caller"
            slot.reference["revision"] = 999
            assert slot.settings == getattr(protocol, slot.role)["settings"]
            assert not any(
                hasattr(slot, name)
                for name in ("attachment", "eligibility", "active_revision", "cloud_workspace_id")
            )
            with pytest.raises((FrozenInstanceError, AttributeError)):
                slot.purpose = "general"
            with pytest.raises(TypeError):
                pickle.dumps(slot)
        with pytest.raises((FrozenInstanceError, AttributeError)):
            context.slots = ()
        for serialize in (pickle.dumps, copy.copy, copy.deepcopy):
            with pytest.raises(TypeError):
                serialize(context)
        assert context.recheck() is context
    with pytest.raises((ValueError, HTTPException)):
        context.recheck()
    assert sql and all(
        type(query) is str and query.lstrip().upper().startswith("SELECT") for query in sql
    )
    assert not any("default" in query.lower() for query in sql)
    assert activation_snapshot(protocol) == before


@pytest.mark.parametrize(
    "template,profile_id,purpose",
    [
        ("managed-agent", None, "general"),
        ("managed-agent", "coding", "code"),
        ("managed-agent", "research", "investigation"),
        ("support-agent", None, "investigation"),
        ("decision-advisor", None, "decision"),
        ("troubleshooter", None, "troubleshooting"),
        ("judge", None, "judging"),
    ],
)
def test_actual_authored_root_uses_existing_purpose_mapping(
    protocol, template, profile_id, purpose
):
    value = settings()
    value["template_id"] = template
    value["output_contract_id"] = {
        "managed-agent": "task-result",
        "support-agent": "diagnostic-task-result",
        "decision-advisor": "decision-task-result",
        "troubleshooter": "troubleshooting-task-result",
        "judge": "judge-task-result",
    }[template]
    if profile_id:
        profile = next(
            row for row in SpecialistContracts().profiles() if row["profile_id"] == profile_id
        )
        value["profile"] = {key: profile[key] for key in ("profile_id", "revision", "digest")}
    revise(protocol, "root", value)
    identity = admit(protocol)
    with current(protocol) as authority:
        context = read_activation_binding_context(authority, identity)
        assert [slot.purpose for slot in context.slots] == [purpose, "review", "verification"]
        assert context.slots[0].settings == value


@pytest.mark.parametrize("role", ["root", "reviewer", "verifier"])
def test_configured_selection_is_preserved_without_resolution(protocol, role):
    value = settings()
    profile = next(row for row in SpecialistContracts().profiles() if row["profile_id"] == "coding")
    value["template_id"], value["output_contract_id"] = (
        profile["template_id"],
        profile["output_contract_id"],
    )
    value["profile"] = {key: profile[key] for key in ("profile_id", "revision", "digest")}
    value["model_selection"] = {
        "configuration_id": "deliberately-unresolved",
        "caching": None,
        "settings": {"reasoning_effort": None, "temperature": None, "max_output_tokens": None},
        "settings_capability_digest": None,
    }
    revise(protocol, role, value)
    identity = admit(protocol)
    with current(protocol) as authority:
        context = read_activation_binding_context(authority, identity)
        assert [slot.purpose for slot in context.slots] == [
            "code" if role == "root" else "investigation",
            "review",
            "verification",
        ]
        for slot in context.slots:
            assert slot.model_selection == (value["model_selection"] if slot.role == role else None)
        selected = next(slot for slot in context.slots if slot.role == role)
        selected.model_selection["settings"]["temperature"] = 1
        assert selected.model_selection == value["model_selection"]


@pytest.mark.parametrize(
    "kind",
    [
        "root",
        "reviewer",
        "verifier",
        "disable-root",
        "disable-reviewer",
        "disable-verifier",
        "assignment",
        "policy",
    ],
)
def test_current_original_refuses_changed_or_disabled_dependencies(protocol, kind):
    identity = admit(protocol)
    saved = original(protocol, identity).canonical_bytes
    if kind.startswith("disable-"):
        selected = getattr(protocol, kind.removeprefix("disable-"))
        response = protocol.client.post(
            protocol.agent_base + "/" + selected["agent_definition_id"] + "/disable",
            json={
                "expected_revision": selected["revision"],
                "candidate_digest": selected["candidate_digest"],
            },
            headers=protocol.headers(protocol.session),
        )
        assert response.status_code == 200, response.text
    elif kind in ("root", "reviewer", "verifier"):
        revise(protocol, kind, settings("Changed"))
    elif kind == "assignment":
        assert assignment_post(protocol, assignment_body(protocol, 1)).status_code == 200
    else:
        assert policy_post(protocol, policy_body("withdraw")).status_code == 200
    with current(protocol) as authority, pytest.raises((ValueError, HTTPException)):
        read_activation_binding_context(authority, identity)
    assert original(protocol, identity).canonical_bytes == saved


@pytest.mark.parametrize(
    "kind", ["membership", "principal", "provider", "recovery", "permission", "session"]
)
def test_current_original_refuses_changed_human_authority(protocol, kind):
    identity = admit(protocol)
    # Fixture-only revocation; no positive proof is attributed to these writes.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        if kind == "membership":
            db.execute(
                "DELETE FROM aep.group_memberships WHERE tenant_id=%s AND user_id=%s",
                (protocol.tenant, protocol.person),
            )
        elif kind == "principal":
            db.execute(
                "UPDATE aep.principals SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s AND principal_id=%s",
                (protocol.tenant, protocol.person),
            )
        elif kind == "provider":
            db.execute(
                "UPDATE aep.identity_providers SET state='disabled' WHERE tenant_id=%s",
                (protocol.tenant,),
            )
        elif kind == "recovery":
            db.execute(
                "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,'{recovery_generation}','\"changed-generation\"'::jsonb) WHERE tenant_id=%s AND principal_id=%s",
                (protocol.tenant, protocol.person),
            )
        elif kind == "permission":
            db.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id='project-agent-administrator'",
                (protocol.tenant,),
            )
        else:
            db.execute(
                "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s AND principal_id=%s",
                (protocol.tenant, protocol.person),
            )
    with pytest.raises((ValueError, HTTPException)), current(protocol) as authority:
        read_activation_binding_context(authority, identity)


def test_original_human_and_absent_scope_are_not_interchangeable(protocol):
    identity = admit(protocol)
    with current(protocol) as authority, pytest.raises(HTTPException):
        read_activation_binding_context(authority, "absent")
    with assignment_protocol(protocol.database) as foreign:
        foreign.activation_url = (
            foreign.agent_base + "/" + foreign.root["agent_definition_id"] + "/activate"
        )
        with current(foreign) as authority, pytest.raises(HTTPException):
            read_activation_binding_context(authority, identity)
    client = protocol.client
    try:
        protocol.client = protocol.root_browser
        with current(protocol) as authority, pytest.raises((ValueError, HTTPException)):
            read_activation_binding_context(authority, identity)
    finally:
        protocol.client = client


@pytest.mark.parametrize("when", ["before", "after-slot", "recheck"])
def test_same_event_cancellation_never_returns_context(protocol, monkeypatch, when):
    identity = admit(protocol)
    event = Event()
    with current(protocol, cancel_event=event) as authority:
        if when == "recheck":
            context = read_activation_binding_context(authority, identity)
            event.set()
        elif when == "before":
            event.set()
        else:
            real = bindings._settings_slot

            def cancel(*args, **kwargs):
                result = real(*args, **kwargs)
                if result.role == "verifier":
                    event.set()
                return result

            monkeypatch.setattr(bindings, "_settings_slot", cancel)
        try:
            with pytest.raises(RuntimeError, match="verification_cancelled"):
                if when == "recheck":
                    context.recheck()
                else:
                    read_activation_binding_context(authority, identity)
        finally:
            event.clear()


def test_expiry_invalidates_same_transaction_context(protocol):
    # Shorten the actual original session before admission; no clock monkeypatch.
    assert assignment_post(protocol).status_code == 200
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
    client = protocol.client
    context = None
    rejected = False
    try:
        protocol.client = protocol.root_browser
        with pytest.raises((ValueError, HTTPException)), current(protocol) as authority:
            context = read_activation_binding_context(authority, admitted.json()["invocation_id"])
            time.sleep(max(0, (expiry - authority.fresh()).total_seconds()) + 0.05)
            try:
                context.recheck()
            except (ValueError, HTTPException):
                rejected = True
                raise
        assert context is not None and rejected
    finally:
        protocol.client = client


def test_cancellation_after_last_authority_check_does_not_return(protocol, monkeypatch):
    identity, event = admit(protocol), Event()
    with current(protocol, cancel_event=event) as authority:
        real_slot, real_manage = bindings._settings_slot, type(authority).manage
        armed = False

        def slot(*args, **kwargs):
            nonlocal armed
            result = real_slot(*args, **kwargs)
            armed = result.role == "verifier"
            return result

        def manage(owner):
            now = real_manage(owner)
            if owner is authority and armed:
                event.set()
            return now

        with monkeypatch.context() as patch:
            patch.setattr(bindings, "_settings_slot", slot)
            patch.setattr(type(authority), "manage", manage)
            try:
                with pytest.raises(RuntimeError, match="verification_cancelled"):
                    read_activation_binding_context(authority, identity)
            finally:
                event.clear()
