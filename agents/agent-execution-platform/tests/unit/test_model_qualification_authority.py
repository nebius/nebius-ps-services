"""Inert SQL record/order controls, not original phase, authority or RLS proof.

Preclaim tests explicitly replace only the phase-check seam with synthetic actor
and credential facts. Real fixed-entry/phase custody is covered by the separate
backend Controller suites; these unit facts cannot authorize a product call.
"""

import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.contracts import canonical_json
from ai_support.domain import Domain
from ai_support.model_configurations import qualification_publication as publication
from ai_support.model_configurations import qualification_store as store


class Result:
    def __init__(self, value):
        self.value = value

    def fetchone(self):
        return self.value


class Connection:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []

    def execute(self, query, params=()):
        self.statements.append((query, params))
        if query.startswith("SELECT set_config"):
            return Result(None)
        if query.startswith("SELECT tenant_id"):
            return Result((params[0],))
        for prefix, value in self.rows.items():
            if query.startswith(prefix):
                return Result(value(params) if callable(value) else value)
        raise AssertionError(query)


def admission(monkeypatch, permissions=("project.models.manage",)):
    domain = object.__new__(Domain)
    authority = SimpleNamespace(
        project_permissions=permissions, current_session=SimpleNamespace(principal_id="actor")
    )
    observations = []

    def current(_self, connection, tenant, session, project, *, content):
        observations.append((tenant, session, project, content))
        return authority

    monkeypatch.setattr(Domain, "current_project_authority", current)
    return publication.PublisherAdmission(domain, "tenant", "a" * 64), authority, observations


def test_scope_authority_is_resolved_for_every_sorted_project_before_model_reads(monkeypatch):
    owner, _, seen = admission(monkeypatch)
    connection = Connection({})
    result = publication.lock_project_authorities(
        connection, owner, [("tenant", "z"), ("tenant", "a")]
    )
    assert list(result) == [("tenant", "a"), ("tenant", "z")]
    assert [row[2] for row in seen] == ["a", "z"]
    assert all(row[3] is True for row in seen)
    assert "FOR SHARE" in connection.statements[2][0]


def test_active_carryover_preserves_newer_draft_state_and_blockers():
    mapping = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "configuration_id": "model",
        "configuration_revision": 1,
    }
    head = {
        "revision": 2,
        "active_revision": 1,
        "state": "draft",
        "blocking_codes": ["configuration_unavailable"],
    }
    connection = Connection({"UPDATE aep.project_model_configurations": ("model",)})
    publication.promote_publication_models(
        connection, mappings=[mapping], expected_heads={("tenant", "project", "model"): head}
    )
    writes = [params for query, params in connection.statements if query.startswith("UPDATE")]
    assert writes[0][0] == 1
    assert writes[0][1] == "draft" and writes[0][2].obj == ["configuration_unavailable"]


def test_fresh_activation_marks_selected_head_active_and_clears_its_blockers():
    mapping = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "configuration_id": "model",
        "configuration_revision": 2,
    }
    head = {
        "revision": 2,
        "active_revision": 1,
        "state": "draft",
        "blocking_codes": ["configuration_unavailable"],
    }
    connection = Connection({"UPDATE aep.project_model_configurations": ("model",)})
    publication.promote_publication_models(
        connection, mappings=[mapping], expected_heads={("tenant", "project", "model"): head}
    )
    write = next(params for query, params in connection.statements if query.startswith("UPDATE"))
    assert write[0:2] == (2, "active") and write[2].obj == []


def test_non_head_mapping_cannot_invent_an_active_carryover():
    mapping = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "configuration_id": "model",
        "configuration_revision": 1,
    }
    head = {"revision": 2, "active_revision": None, "state": "draft", "blocking_codes": []}
    connection = Connection({})
    with pytest.raises(HTTPException) as error:
        publication.promote_publication_models(
            connection, mappings=[mapping], expected_heads={("tenant", "project", "model"): head}
        )
    assert error.value.status_code == 409 and not connection.statements


@pytest.mark.parametrize("kind", ["foreign", "permission", "fake"])
def test_scope_authority_never_accepts_foreign_or_fabricated_context(monkeypatch, kind):
    owner, _, seen = admission(
        monkeypatch, () if kind == "permission" else ("project.models.manage",)
    )
    connection = Connection({})
    with pytest.raises((HTTPException, ValueError)):
        publication.lock_project_authorities(
            connection,
            object() if kind == "fake" else owner,
            [("foreign" if kind == "foreign" else "tenant", "project")],
        )
    if kind != "permission":
        assert not connection.statements and not seen


def operation_fixture():
    project = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "configuration_id": "model",
        "revision": 1,
        "candidate_digest": "a" * 64,
        "requires_credentials_manage": False,
    }
    context = {
        "project_revision": project,
        "connection_revision": {},
        "authority": {},
        "admitted_at": "2030-01-01T00:00:00Z",
        "approval_document": {},
    }
    record = {
        "operation_id": "operation",
        "tenant_id": "tenant",
        "application_project_id": "project",
        "configuration_id": "model",
        "revision": 1,
        "candidate_digest": "a" * 64,
        "kind": "probe",
        "state": "accepted",
        "blocking_codes": [],
        "created_at": "2030-01-01T00:00:00Z",
    }
    return context, record


def test_operation_reader_returns_original_detached_context_after_authentication(monkeypatch):
    owner, _, seen = admission(monkeypatch)
    context, record = operation_fixture()
    connection = Connection({"SELECT principal_id": ("actor", canonical_json(context), record)})
    actual = store._read_probe_operation(
        connection,
        admission=owner,
        tenant_id="tenant",
        application_project_id="project",
        operation_id="operation",
    )
    assert actual == {"record": record, "context": context} and seen
    actual["record"]["state"] = "failed"
    assert record["state"] == "accepted"


def preclaim_fixture(monkeypatch, state="accepted", *, claimed=None):
    owner, authority, seen = admission(monkeypatch)
    context, original = operation_fixture()
    context["authority"] = {"principal_id": "actor"}
    current = {**original, "state": state}
    if state == "failed":
        current["blocking_codes"] = ["qualification_unavailable"]
    connection = Connection(
        {
            "SELECT state,context_bytes": (state, canonical_json(context), current, claimed),
            "UPDATE aep.project_model_operations": None,
        }
    )
    phase = SimpleNamespace(operation={"record": original, "context": context})

    def synthetic_phase_facts(actual_connection, actual_phase, operation):
        # Deliberate SQL-mechanics seam: no ModelQualificationPhase or registry
        # custody is constructed, and these facts are never production authority.
        assert actual_connection is connection and actual_phase is phase
        assert operation is phase.operation
        project = operation["context"]["project_revision"]
        current = publication.lock_project_authorities(
            connection, owner, [(project["tenant_id"], project["application_project_id"])]
        )[(project["tenant_id"], project["application_project_id"])]
        if (
            current.current_session.principal_id
            != operation["context"]["authority"]["principal_id"]
            or project["requires_credentials_manage"]
            and "project.credentials.manage" not in current.project_permissions
        ):
            raise HTTPException(403)

    monkeypatch.setattr(store, "_qualification_phase", synthetic_phase_facts)
    return owner, authority, seen, connection, phase


def test_preclaim_refusal_is_fixed_terminal_record_and_never_claims(monkeypatch):
    owner, _, seen, connection, phase = preclaim_fixture(monkeypatch)
    result = store._fail_probe_preclaim(connection, phase=phase, operation=phase.operation)
    assert result == {
        **phase.operation["record"],
        "state": "failed",
        "blocking_codes": ["qualification_unavailable"],
    }
    writes = [(q, p) for q, p in connection.statements if q.startswith("UPDATE")]
    assert len(writes) == 1 and "send_claimed_at" not in writes[0][0] and len(seen) == 3


def test_exact_preclaim_failure_replays_without_writes(monkeypatch):
    owner, _, seen, connection, phase = preclaim_fixture(monkeypatch, "failed")
    result = store._fail_probe_preclaim(connection, phase=phase, operation=phase.operation)
    assert result["state"] == "failed" and len(seen) == 2
    assert not any(q.startswith("UPDATE") for q, _ in connection.statements)


@pytest.mark.parametrize(
    "state,claimed",
    [
        ("running", "claimed"),
        ("reconciliation_required", None),
        ("succeeded", None),
        ("accepted", "claimed"),
    ],
)
def test_preclaim_refusal_never_erases_running_unknown_or_terminal_state(
    monkeypatch, state, claimed
):
    owner, _, _, connection, phase = preclaim_fixture(monkeypatch, state, claimed=claimed)
    with pytest.raises(ValueError):
        store._fail_probe_preclaim(connection, phase=phase, operation=phase.operation)
    assert not any(q.startswith("UPDATE") for q, _ in connection.statements)


@pytest.mark.parametrize("timing", ["before", "after_lock"])
def test_preclaim_refusal_requires_current_rights_even_after_lock_wait(monkeypatch, timing):
    owner, authority, _, connection, phase = preclaim_fixture(monkeypatch)
    execute = connection.execute

    def observed(query, params=()):
        result = execute(query, params)
        if "FOR UPDATE" in query:
            authority.project_permissions = ()
        return result

    if timing == "before":
        authority.project_permissions = ()
    else:
        monkeypatch.setattr(connection, "execute", observed)
    with pytest.raises(HTTPException) as error:
        store._fail_probe_preclaim(connection, phase=phase, operation=phase.operation)
    assert error.value.status_code == 403
    assert not any(q.startswith("UPDATE") for q, _ in connection.statements)


def test_preclaim_refusal_preserves_original_credential_permission_narrowing(monkeypatch):
    owner, _, _, connection, phase = preclaim_fixture(monkeypatch)
    phase.operation["context"]["project_revision"]["requires_credentials_manage"] = True
    with pytest.raises(HTTPException) as error:
        store._fail_probe_preclaim(connection, phase=phase, operation=phase.operation)
    assert error.value.status_code == 403
    assert not any(q.startswith("SELECT state") for q, _ in connection.statements)


def test_inert_phase_facts_cannot_enter_original_preclaim_custody():
    context, record = operation_fixture()
    phase = SimpleNamespace(operation={"context": context, "record": record})
    connection = Connection({})
    with pytest.raises(ValueError, match="original phase unavailable"):
        store._fail_probe_preclaim(connection, phase=phase, operation=phase.operation)
    assert not connection.statements


@pytest.mark.parametrize(
    "change",
    ["actor", "project", "revision", "candidate", "credentials", "missing", "local-validation"],
)
def test_operation_reader_rejects_authority_and_original_context_drift(monkeypatch, change):
    owner, _, _ = admission(monkeypatch)
    context, record = operation_fixture()
    actor = "foreign" if change == "actor" else "actor"
    if change == "project":
        context["project_revision"]["application_project_id"] = "foreign"
    if change == "revision":
        context["project_revision"]["revision"] = 2
    if change == "candidate":
        context["project_revision"]["candidate_digest"] = "b" * 64
    if change == "credentials":
        context["project_revision"]["requires_credentials_manage"] = True
    if change == "local-validation":
        record["kind"] = "validate"
    connection = Connection(
        {
            "SELECT principal_id": None
            if change == "missing"
            else (actor, canonical_json(context), record)
        }
    )
    with pytest.raises((ValueError, HTTPException)):
        store._read_probe_operation(
            connection,
            admission=owner,
            tenant_id="tenant",
            application_project_id="project",
            operation_id="operation",
        )
    assert not any(query.startswith(("INSERT", "UPDATE")) for query, _ in connection.statements)


def mappings():
    return [
        {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "configuration_id": identity,
            "configuration_revision": 1,
            "environment_id": "environment",
            "candidate_digest": "a" * 64,
            "settings": {"connection_id": connection},
            "source_pins": {"connection_revision": 1},
        }
        for identity, connection in (("a", "z"), ("z", "a"))
    ]


def test_all_connection_locks_precede_any_model_lock_and_active_draft_carryover_is_retained():
    values = mappings()
    connection = Connection(
        {
            "SELECT revision,credential_generation": (1, None, "draft"),
            "SELECT revision,active_revision": (2, 1, "environment", None, "draft", []),
            "SELECT settings,candidate_digest": lambda params: (
                next(row["settings"] for row in values if row["configuration_id"] == params[2]),
                "a" * 64,
                {"connection_revision": 1},
                False,
            ),
        }
    )
    heads = publication.lock_model_heads(connection, list(reversed(values)))
    locks = [query for query, _ in connection.statements if "FOR " in query]
    assert ["model_connections" in query for query in locks] == [True, True, False, False]
    assert all(head["revision"] == 2 and head["active_revision"] == 1 for head in heads.values())


@pytest.mark.parametrize(
    "change", ["connection-revision", "environment", "generation", "settings", "pins"]
)
def test_model_publication_locks_refuse_changed_exact_sources(change):
    value = mappings()[0]
    actual_settings = copy.deepcopy(value["settings"])
    if change == "settings":
        actual_settings["connection_id"] = "foreign"
    connection = Connection(
        {
            "SELECT revision,credential_generation": (
                2 if change == "connection-revision" else 1,
                None,
                "draft",
            ),
            "SELECT revision,active_revision": (
                1,
                None,
                "foreign" if change == "environment" else "environment",
                1 if change == "generation" else None,
                "draft",
                [],
            ),
            "SELECT settings,candidate_digest": (
                actual_settings,
                "a" * 64,
                {"connection_revision": 2 if change == "pins" else 1},
                False,
            ),
        }
    )
    with pytest.raises(HTTPException) as error:
        publication.lock_model_heads(connection, [value])
    assert error.value.status_code == 409
