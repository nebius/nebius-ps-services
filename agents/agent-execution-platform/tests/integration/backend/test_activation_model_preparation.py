"""Genuine M68 invocation/M63 default producers; preparation grants no model use.

Fixture startup approvals, local TLS/OIDC, grants and the explicitly labeled
active-predecessor control are setup only, never qualification or model authority.
"""

import copy
import os
import pickle
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from threading import Event

import pytest
from fastapi import HTTPException
from psycopg import Connection
from psycopg.errors import ForeignKeyViolation
from tests.fixtures.duty_assignments import author, create
from tests.fixtures.duty_assignments import post as assignment_post
from tests.fixtures.duty_policy import body as policy_body
from tests.integration.backend import test_project_model_configurations as models
from tests.integration.backend.test_activation_bindings import revise
from tests.integration.backend.test_agent_drafts import activation_snapshot, settings
from tests.integration.backend.test_agent_invocations import InvocationDatabase, activate, current
from tests.integration.backend.test_duty_assignments import wait_for_lock
from tests.unit.test_model_defaults import selection, update

from ai_support.agents import activation_model_preparation as preparation
from ai_support.agents.activation_bindings import read_activation_binding_context
from ai_support.agents.activation_model_preparation import prepare_activation_model_choices
from ai_support.agents.invocation_records import sha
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
def protocol(database, monkeypatch, request):
    generator = models.protocol.__wrapped__(database, monkeypatch, request)
    trial = next(generator)
    pid, directory = trial.server.pid, str(trial.directory)
    database.observe_custody("protocol-allocated", pid=pid, directory=directory)
    try:
        models.grant(trial, "project-agent-administrator")
        with database.connect() as db:
            models.scoped(db, trial)
            db.execute(
                "INSERT INTO aep.role_assignments(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) VALUES (%s,'duty-publisher',%s,'agent-administrator',NULL,1)",
                (trial.tenant, trial.group),
            )
            # The model fixture uses a tenant group. The existing author fixture
            # discovers project groups, so provision its exact scoped grants.
            db.execute(
                "INSERT INTO aep.groups VALUES (%s,'candidate-authors','Candidate authors',%s,1)",
                (trial.tenant, trial.project),
            )
            for role in ("project-agent-administrator", "model-administrator"):
                db.execute(
                    "INSERT INTO aep.role_assignments VALUES (%s,%s,'candidate-authors',%s,%s,1)",
                    (trial.tenant, "authors-" + role, role, trial.project),
                )
        trial.session = trial.client.get(
            "/v1/session", params={"application_project_id": trial.project}
        ).json()
        trial.agent_base = trial.base.replace("model-configurations", "agents")
        trial.defaults_url = trial.base.replace("model-configurations", "agent-defaults")
        trial.policy_url = trial.base.replace(
            "model-configurations", "agent-administration/mandatory-duty-policy"
        )
        with (
            author(trial, "root") as (root_browser, root_session),
            author(trial, "duty") as (duty_browser, duty_session),
        ):
            trial.root = create(trial, root_browser, root_session, "Root")
            trial.reviewer = create(trial, duty_browser, duty_session, "Reviewer")
            trial.verifier = create(trial, duty_browser, duty_session, "Verifier")
            trial.root_browser, trial.root_session = root_browser, root_session
            trial.duty_browser, trial.duty_session = duty_browser, duty_session
            trial.assignment_url = (
                trial.agent_base
                + "/"
                + trial.root["agent_definition_id"]
                + "/mandatory-duty-assignments"
            )
            trial.activation_url = (
                trial.agent_base + "/" + trial.root["agent_definition_id"] + "/activate"
            )
            yield trial
    finally:
        with pytest.raises(StopIteration):
            next(generator)
        assert trial.server is None and trial.custody is None
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
        database.observe_custody("protocol-absence", pid=pid, process_absent=True)


def model(trial, purpose="investigation"):
    response = models.create(trial, purpose=purpose)
    assert response.status_code == 200, response.text
    return response.json()


def configured(trial, role, value):
    authored = settings(role)
    authored["model_selection"] = value
    revise(trial, role, authored)


def save_defaults(trial, value):
    return trial.client.post(trial.defaults_url, json=value, headers=trial.headers(trial.session))


def admit(trial, **kwargs):
    trial.session = trial.client.get(
        "/v1/session", params={"application_project_id": trial.project}
    ).json()
    policy = trial.client.post(
        trial.policy_url, json=policy_body(), headers=trial.headers(trial.session)
    )
    assert policy.status_code == 200, policy.text
    trial.policy = policy.json()
    assigned = assignment_post(trial)
    assert assigned.status_code == 200, assigned.text
    result = activate(trial, **kwargs)
    assert result.status_code == 202, result.text
    return result.json()["invocation_id"]


@pytest.mark.parametrize("configured_only", [False, True])
def test_binding_first_refuses_preparation_before_any_earlier_lock(
    protocol, monkeypatch, configured_only
):
    value = selection(model(protocol)["configuration_id"])
    for role in ("root", "reviewer", "verifier") if configured_only else ("root",):
        configured(protocol, role, value)
    identity = admit(protocol)
    with current(protocol) as authority:
        binding = read_activation_binding_context(authority, identity)
        queries, execute = [], Connection.execute

        def observe(connection, query, *args, **kwargs):
            if connection is authority.db:
                queries.append(query)
            return execute(connection, query, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Connection, "execute", observe)
            with pytest.raises(ValueError):
                prepare_activation_model_choices(authority, identity)
        assert not any(
            "pg_advisory_xact_lock" in query or "FOR SHARE" in query or "FOR UPDATE" in query
            for query in queries
        )
        assert binding.recheck() is binding


def test_savepoint_rollback_cannot_leave_a_current_defaults_guard(protocol):
    configured(protocol, "root", selection(model(protocol)["configuration_id"]))
    identity = admit(protocol)
    with current(protocol) as authority:
        with authority.db.transaction(force_rollback=True):
            result = prepare_activation_model_choices(authority, identity)
            assert result.recheck() is result
        assert authority.fresh()
        with pytest.raises(ValueError):
            result.recheck()


def test_configured_bypasses_defaults_and_result_is_immutable_nonserializable(
    protocol, monkeypatch
):
    value = selection(model(protocol)["configuration_id"])
    value["settings"].update(reasoning_effort="authored", temperature=0.4, max_output_tokens=17)
    for role in ("root", "reviewer", "verifier"):
        configured(protocol, role, value)
    identity = admit(protocol)
    before = activation_snapshot(protocol)
    queries = []
    with current(protocol) as authority:
        execute = Connection.execute

        def observe(connection, query, *args, **kwargs):
            if connection is authority.db:
                queries.append(query)
            return execute(connection, query, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Connection, "execute", observe)
            result = prepare_activation_model_choices(authority, identity)
            assert result.recheck() is result
        assert [choice.source for choice in result.choices] == ["configured"] * 3
        for choice, candidate in zip(result.choices, result.binding.slots, strict=True):
            assert choice.candidate is candidate and choice.selection == value
            assert choice.default_provenance["state"] == "unconsulted"
            choice.selection["settings"]["temperature"] = 2
            choice.default_provenance["state"] = "caller"
            assert choice.selection == value and choice.default_provenance["state"] == "unconsulted"
            with pytest.raises((FrozenInstanceError, AttributeError)):
                choice.source = "caller"
            with pytest.raises(TypeError):
                pickle.dumps(choice)
        for transform in (pickle.dumps, copy.copy, copy.deepcopy):
            with pytest.raises(TypeError):
                transform(result)
    with pytest.raises((ValueError, HTTPException)):
        result.recheck()
    assert not any(
        "project_agent_default" in str(query) or "project-agent-defaults" in str(query)
        for query in queries
    )
    assert activation_snapshot(protocol) == before


@pytest.mark.parametrize("present", [False, True])
def test_absent_and_all_null_defaults_are_distinct_whole_parent_fallback(
    protocol, present, monkeypatch
):
    root_selection = selection(model(protocol)["configuration_id"])
    root_selection["settings"].update(
        reasoning_effort="authored", temperature=0.8, max_output_tokens=19
    )
    root_selection["settings_capability_digest"] = "a" * 64
    root_selection["caching"] = {
        "option_id": "authored",
        "capability_digest": "b" * 64,
        "policy_digest": "c" * 64,
    }
    configured(protocol, "root", root_selection)
    if present:
        assert save_defaults(protocol, update()).status_code == 200
    identity, queries = admit(protocol), []
    before = activation_snapshot(protocol)
    with current(protocol) as authority:
        execute = Connection.execute

        def observe(connection, query, *args, **kwargs):
            if connection is authority.db:
                queries.append((query, args[0] if args else None))
            return execute(connection, query, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Connection, "execute", observe)
            result = prepare_activation_model_choices(authority, identity)
            split = len(queries)
            result.recheck()
        assert [choice.source for choice in result.choices] == ["configured", "parent", "parent"]
        assert all(choice.selection == root_selection for choice in result.choices)
        for choice in result.choices[1:]:
            provenance = choice.default_provenance
            assert provenance["state"] == ("present" if present else "absent")
            assert provenance["revision"] == (1 if present else None)
            assert choice.parent_agent_definition_id == protocol.root["agent_definition_id"]
            if present:
                assert provenance["member"]["selection"] is None
                assert provenance["member"]["configuration_revision"] is None
        guards = [
            index
            for index, (query, params) in enumerate(queries)
            if "pg_advisory_xact_lock_shared" in query
            and params
            and type(params[0]) is str
            and '"aep.project-agent-defaults.v1"' in params[0]
        ]
        heads = [
            index
            for index, (query, _) in enumerate(queries)
            if "agent_invocation_heads" in query and "FOR UPDATE" in query
        ]
        assert len(guards) == 1 and guards[0] < heads[0] < split
        assert all(query.lstrip().upper().startswith("SELECT") for query, _ in queries)
    assert activation_snapshot(protocol) == before


def test_exact_purpose_default_members_retain_original_revision_and_digest(protocol):
    value = update()
    originals = {}
    for purpose in ("investigation", "review", "verification"):
        originals[purpose] = model(protocol, purpose)
        value["purpose_defaults"][purpose] = selection(originals[purpose]["configuration_id"])
    saved = save_defaults(protocol, value)
    assert saved.status_code == 200, saved.text
    identity = admit(protocol)
    before = activation_snapshot(protocol)
    with current(protocol) as authority:
        result = prepare_activation_model_choices(authority, identity)
        for choice in result.choices:
            purpose = choice.candidate.purpose
            provenance = choice.default_provenance
            assert choice.source == "purpose_default"
            assert choice.selection == value["purpose_defaults"][purpose]
            assert provenance["revision"] == 1
            assert provenance["record_sha256"] == sha(canonical_json(saved.json()))
            assert provenance["member"]["configuration_revision"] == originals[purpose]["revision"]
            assert (
                provenance["member"]["candidate_digest"] == originals[purpose]["candidate_digest"]
            )
        assert result.recheck() is result
    assert activation_snapshot(protocol) == before


@pytest.mark.parametrize("present", [False, True])
def test_root_has_no_parent_fallback(protocol, present):
    if present:
        assert save_defaults(protocol, update()).status_code == 200
    identity = admit(protocol)
    with current(protocol) as authority, pytest.raises(ValueError):
        prepare_activation_model_choices(authority, identity)


def test_invalid_present_configured_tier_cannot_use_valid_default(protocol):
    record = model(protocol)
    value = update()
    value["purpose_defaults"]["investigation"] = selection(record["configuration_id"])
    assert save_defaults(protocol, value).status_code == 200
    configured_value = selection(record["configuration_id"])
    configured_value["settings"]["max_output_tokens"] = 1.0
    # The frozen authored-AgentSettings path accepts this JSON number. The new
    # consumer must refuse its raw stored type before canonicalization erases it.
    configured(protocol, "root", configured_value)
    identity = admit(protocol)
    with current(protocol) as authority, pytest.raises(ValueError):
        prepare_activation_model_choices(authority, identity)


@pytest.mark.parametrize("existing", [False, True])
def test_consulted_guard_serializes_default_creation_and_update(protocol, existing):
    configured(protocol, "root", selection(model(protocol)["configuration_id"]))
    if existing:
        assert save_defaults(protocol, update()).status_code == 200
    identity = admit(protocol)
    with ThreadPoolExecutor(max_workers=1) as workers:
        with current(protocol) as authority:
            result = prepare_activation_model_choices(authority, identity)
            future = workers.submit(save_defaults, protocol, update(int(existing)))
            wait_for_lock(protocol, future)
            assert result.recheck() is result and not future.done()
        saved = future.result(timeout=10)
    assert saved.status_code == 200, saved.text
    with current(protocol) as authority:
        latest = prepare_activation_model_choices(authority, identity)
        assert latest.choices[1].default_provenance["revision"] == int(existing) + 1


def test_unqualified_active_predecessor_fixture_is_protected_refusal(protocol):
    record = model(protocol)
    # Retain the observed refusal rather than fabricate a gateway original.
    with pytest.raises(ForeignKeyViolation), protocol.database.connect() as db:
        models.scoped(db, protocol)
        db.execute(
            "UPDATE aep.project_model_configurations SET active_revision=1 WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s",
            (protocol.tenant, protocol.project, record["configuration_id"]),
        )
    assert (
        protocol.client.get(protocol.base + "/" + record["configuration_id"]).json()[
            "active_revision"
        ]
        is None
    )


def test_original_default_pin_survives_newer_desired_draft_without_active_claim(protocol):
    record = model(protocol)
    value = update()
    value["purpose_defaults"]["investigation"] = selection(record["configuration_id"])
    assert save_defaults(protocol, value).status_code == 200
    revised = models.post(
        protocol,
        protocol.base + "/" + record["configuration_id"] + "/revisions",
        {"expected_revision": 1, "settings": {**record["settings"], "max_output_tokens": 50}},
    )
    assert revised.status_code == 200 and revised.json()["revision"] == 2
    assert revised.json()["active_revision"] is None and revised.json()["state"] == "draft"
    identity = admit(protocol)
    before = activation_snapshot(protocol)
    with current(protocol) as authority:
        result = prepare_activation_model_choices(authority, identity)
        member = result.choices[0].default_provenance["member"]
        assert (
            member["configuration_revision"] == 1
            and member["candidate_digest"] == record["candidate_digest"]
        )
    assert activation_snapshot(protocol) == before


@pytest.mark.parametrize("mode", ["missing-read", "read-without-manage"])
def test_current_models_read_is_required_but_manage_is_not(protocol, mode):
    configured(protocol, "root", selection(model(protocol)["configuration_id"]))
    models.revoke(protocol, "model-administrator")
    if mode == "read-without-manage":
        models.grant(protocol, "run-operator")
    identity = admit(protocol)
    with current(protocol) as authority:
        permissions = authority._duty.context.authority.project_permissions
        assert "project.models.manage" not in permissions
        if mode == "missing-read":
            assert "project.models.read" not in permissions
            with pytest.raises(HTTPException) as caught:
                prepare_activation_model_choices(authority, identity)
            assert caught.value.status_code == 403
        else:
            assert prepare_activation_model_choices(authority, identity).recheck()


@pytest.mark.parametrize("kind", ["permission", "recovery"])
def test_changed_original_authority_refuses_preparation(protocol, kind):
    configured(protocol, "root", selection(model(protocol)["configuration_id"]))
    identity = admit(protocol)
    if kind == "permission":
        models.revoke(protocol, "model-administrator")
    else:
        with protocol.database.connect() as db:
            models.scoped(db, protocol)
            db.execute(
                "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,'{recovery_generation}','\"changed-generation\"'::jsonb) WHERE tenant_id=%s AND principal_id=%s",
                (protocol.tenant, protocol.person),
            )
    with pytest.raises((ValueError, HTTPException)), current(protocol) as authority:
        prepare_activation_model_choices(authority, identity)


@pytest.mark.parametrize("when", ["before", "recheck", "final"])
def test_actual_cancellation_event_refuses_result(protocol, monkeypatch, when):
    configured(protocol, "root", selection(model(protocol)["configuration_id"]))
    identity, event = admit(protocol), Event()
    with current(protocol, cancel_event=event) as authority:
        if when == "recheck":
            result = prepare_activation_model_choices(authority, identity)
            event.set()
        elif when == "before":
            event.set()
        else:
            real = preparation._current

            def cancel(owner):
                now = real(owner)
                event.set()
                return now

            # The final direct preparation check is the second _current call
            # after discovery; select it by result construction, not call count.
            constructor = preparation.CurrentActivationModelPreparation.__init__

            def arm(self, *args, **kwargs):
                constructor(self, *args, **kwargs)
                monkeypatch.setattr(preparation, "_current", cancel)

            monkeypatch.setattr(preparation.CurrentActivationModelPreparation, "__init__", arm)
        try:
            with pytest.raises(RuntimeError, match="verification_cancelled"):
                result.recheck() if when == "recheck" else prepare_activation_model_choices(
                    authority, identity
                )
        finally:
            event.clear()


def test_expiry_refuses_recheck_in_original_transaction(protocol):
    configured(protocol, "root", selection(model(protocol)["configuration_id"]))
    session_hash = digest(protocol.root_browser.cookies.get(COOKIE))
    with protocol.database.connect() as db:
        models.scoped(db, protocol)
        expires = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '3 seconds' WHERE tenant_id=%s AND session_hash=%s RETURNING expires_at",
            (protocol.tenant, session_hash),
        ).fetchone()[0]
        db.execute(
            "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s AND session_hash=%s",
            (expires, protocol.tenant, session_hash),
        )
    identity = admit(protocol, browser=protocol.root_browser, session=protocol.root_session)
    client, result, rejected = protocol.client, None, False
    try:
        protocol.client = protocol.root_browser
        with pytest.raises((ValueError, HTTPException)), current(protocol) as authority:
            result = prepare_activation_model_choices(authority, identity)
            time.sleep(max(0, (expires - authority.fresh()).total_seconds()) + 0.05)
            try:
                result.recheck()
            except (ValueError, HTTPException):
                rejected = True
                raise
        assert result is not None and rejected
    finally:
        protocol.client = client
