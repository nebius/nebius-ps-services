"""Case authority controls without deployment, credential or workflow effects."""

import copy
import importlib.util
import json
import re
import threading
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from psycopg.errors import InsufficientPrivilege
from starlette.requests import Request

from ai_support.api import create_app
from ai_support.cases.authority import CaseAuthority, observation, sha
from ai_support.cases.contracts import CaseWorkflowRegistration
from ai_support.cases.service import Cases
from ai_support.contracts import ContractRegistry, canonical_json

ROOT = Path(__file__).parents[2]
spec = importlib.util.spec_from_file_location(
    "case_fixture", ROOT / "tests/fixtures/case_intake.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
NOW = datetime(2026, 12, 4, 20, 0, tzinfo=UTC)


class Database:
    def __init__(self, rows):
        self.rows = rows
        self.now = NOW
        self.result = None
        self.statements = []
        self.raw = {}
        self.project_status = "provisioning"

    def execute(self, query, parameters=None):
        query = query if isinstance(query, str) else query.as_string()
        self.statements.append(query)
        if "clock_timestamp()" in query:
            self.result = (self.now,)
        elif "SELECT authorization_revision FROM aep.principals" in query:
            self.result = (2,)
        elif "SELECT record->>'status'" in query:
            self.result = (self.project_status,)
        elif "SELECT revision FROM aep.groups" in query:
            self.result = (1,)
        else:
            table = re.search(r'FROM aep\."?([a-z_]+)', query).group(1)
            name = {
                "case_registration_heads": "head",
                "case_registration_observations": "observation",
                "case_source_bindings": "binding",
                "case_audience_projections": "audience",
                "case_source_grants": "principal_grant"
                if parameters[-2] == "principal"
                else "audience_grant",
            }[table]
            value = self.rows.get(name)
            self.result = (
                None
                if value is None
                else (value, self.raw.get(name, canonical_json(value)), sha(value))
            )
        return self

    def fetchone(self):
        return self.result


@pytest.fixture
def setup():
    rows = fixture.predecessor_records(now=NOW)
    db = Database(rows)
    session = {
        "tenant_id": "tenant-case",
        "principal_id": "person-case",
        "authorization_revision": 3,
        "access_state": "active",
        "project_permissions": {
            "application_project_id": "project-case",
            "permissions": ["chat.use", "case.read"],
        },
        "expires_at": (NOW + timedelta(hours=1)).isoformat(),
    }
    domain = SimpleNamespace(
        registry=ContractRegistry(),
        recovery=SimpleNamespace(recovery_generation="recovery-test"),
        secret=b"x" * 32,
    )
    return rows, db, session, domain, CaseAuthority(db, domain, session, rows["parsed_settings"])


@pytest.mark.parametrize("source", [None, "case-source"])
def test_current_record_consumption_is_immutable_and_read_only(setup, source):
    rows, db, _, _, authority = setup
    current = authority.current()
    policy, context = authority.current_source(current, source)
    assert policy == rows["policy"]
    assert current.registration == CaseWorkflowRegistration.from_mapping(
        rows["observation"]["registration"]
    )
    assert (context.expires_at is None) == (source is None)
    projection = context.record
    projection["audience"]["members"].clear()
    assert context.record["audience"]["members"]
    with pytest.raises(FrozenInstanceError):
        context.record_bytes = b"{}"
    assert all(q.startswith("SELECT") for q in db.statements)
    assert not any(
        "credential_connections" in q or "task_permission_authorities" in q for q in db.statements
    )


@pytest.mark.parametrize(
    "path,value",
    [
        (("schema_version",), True),
        (("extra",), True),
        (("registration_digest",), "0" * 64),
        (("registry_sha256",), "0" * 64),
        (("registered_at",), "2026-12-05T20:00:00+00:00"),
        (("verification", "status"), "blocked"),
        (("verification", "cleanup_status"), "reconciliation_required"),
        (("verification", "deployment_id"), "foreign"),
        (("verification", "environment_id"), "foreign"),
        (("verification", "tenant_ids"), ["foreign"]),
        (("verification", "target_scope_ids"), ["foreign"]),
        (("verification", "recovery_generation"), "foreign"),
        (("verification", "verification_id"), "foreign"),
        (("verification_artifact", "tenant_id"), "foreign"),
        (("verification_artifact", "application_project_id"), "foreign"),
        (("verification_artifact", "artifact_id"), "foreign"),
        (("activation", "desired_revision", "generation"), True),
        (("activation", "desired_revision", "environment_id"), "foreign"),
    ],
)
def test_observation_exact_joins_fail_closed(setup, path, value):
    rows, _, _, domain, _ = setup
    observed = copy.deepcopy(rows["observation"])
    target = observed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValueError):
        observation(domain.registry, observed, NOW)


@pytest.mark.parametrize(
    "key,value",
    [
        ("revision", True),
        ("tenant_id", "foreign"),
        ("application_project_id", "foreign"),
        ("deployment_id", "foreign"),
        ("environment_id", "foreign"),
        ("recovery_generation", "old-recovery"),
        ("observation_digest", "0" * 64),
        ("updated_at", "2026-12-05T20:00:00+00:00"),
    ],
)
def test_current_head_binding_controls(setup, key, value):
    rows, _, _, _, authority = setup
    rows["head"][key] = value
    with pytest.raises(ValueError):
        authority.current()


def test_no_declaration_no_head_and_revoked_head_do_not_create_authority(setup):
    rows, db, session, domain, authority = setup
    with pytest.raises(HTTPException) as error:
        CaseAuthority(db, domain, session, None).current()
    assert error.value.status_code == 503
    rows["head"] = None
    with pytest.raises(HTTPException):
        authority.current()
    rows["head"] = fixture.predecessor_records(now=NOW)["head"]
    rows["head"].update(observation_id=None, observation_digest=None)
    with pytest.raises(HTTPException):
        authority.current()


@pytest.mark.parametrize(
    "which", ["head", "observation", "audience", "binding", "principal_grant", "audience_grant"]
)
def test_record_bytes_must_match_owned_canonical_digest(setup, which):
    _, db, _, _, authority = setup
    db.raw[which] = b"{}"
    with pytest.raises(ValueError):
        current = authority.current()
        authority.current_source(current, "case-source")


@pytest.mark.parametrize(
    "key,value",
    [
        ("tenant_authorization_revision", 2),
        ("recovery_generation", "old"),
        ("group_revision", 2),
        ("output_audience_id", "foreign"),
        ("members", []),
        (
            "members",
            [
                {
                    "principal_id": "p",
                    "membership_revision": True,
                    "principal_authorization_revision": 1,
                }
            ],
        ),
        ("observed_at", "2026-12-05T20:00:00+00:00"),
        ("extra", "forbidden"),
    ],
)
def test_audience_complete_current_projection_required(setup, key, value):
    rows, _, _, _, authority = setup
    rows["audience"][key] = value
    with pytest.raises(ValueError):
        authority.current_source(authority.current(), None)


@pytest.mark.parametrize("count", [2, 101])
def test_duplicate_and_oversized_members_refused(setup, count):
    rows, _, _, _, authority = setup
    rows["audience"]["members"] *= count
    with pytest.raises(ValueError):
        authority.current_source(authority.current(), None)


@pytest.mark.parametrize("which", ["principal_grant", "audience_grant"])
@pytest.mark.parametrize(
    "key,value",
    [
        ("source_binding_revision", 2),
        ("source_binding_digest", "0" * 64),
        ("source_reference_digest", "0" * 64),
        ("source_profile_digest", "0" * 64),
        ("tenant_authorization_revision", 2),
        ("recovery_generation", "old"),
        ("connection_id", "foreign"),
        ("connection_generation", True),
        ("connection_authorization_generation", 0),
        ("entitlement_resolver_id", "foreign"),
        ("capability_manifest_digest", "0" * 64),
        ("corpus_id", "foreign"),
        ("revoked_at", "2026-12-04T19:59:00+00:00"),
        ("checked_at", "2026-12-04T20:00:01+00:00"),
        ("checked_at", "2026-12-04T19:54:00+00:00"),
        ("expires_at", "2026-12-04T20:00:00+00:00"),
        (
            "subject",
            {"kind": "principal", "principal_id": "foreign", "principal_authorization_revision": 2},
        ),
    ],
)
def test_sender_and_recipient_source_grants_are_independent(setup, which, key, value):
    rows, _, _, _, authority = setup
    rows[which][key] = value
    with pytest.raises(ValueError):
        authority.current_source(authority.current(), "case-source")


def test_whole_audience_digest_and_member_grant_closure_required(setup):
    rows, _, _, _, authority = setup
    rows["audience_grant"]["member_grants"] = []
    with pytest.raises(ValueError):
        authority.current_source(authority.current(), "case-source")


def test_original_history_does_not_require_new_intake_head(setup):
    rows, _, _, _, authority = setup
    current = authority.current()
    policy, context = authority.current_source(current, "case-source")
    payload = {
        "registration": rows["observation"]["registration"],
        "policy": policy,
        "source_context": context.record,
    }
    rows["head"].update(observation_id=None, observation_digest=None)
    assert authority.historical_source(payload).record == context.record
    rows["principal_grant"]["revoked_at"] = NOW.isoformat()
    with pytest.raises(ValueError):
        authority.historical_source(payload)


def test_expiry_after_wait_and_suspension_block_source_free_access(setup):
    _, db, session, _, authority = setup
    current = authority.current()
    db.now = instant = datetime.fromisoformat(session["expires_at"])
    with pytest.raises(HTTPException) as error:
        authority.current_source(current, None)
    assert error.value.status_code == 401
    db.now = NOW
    db.project_status = "suspended"
    with pytest.raises(ValueError):
        authority.current_source(current, None)
    assert instant > NOW


@pytest.mark.parametrize("permission", ["chat.use", "case.read"])
def test_permission_dispatch_has_no_admin_content_override(setup, permission):
    _, _, session, _, _ = setup
    session["project_permissions"]["permissions"] = ["tenant.admin"]
    with pytest.raises(HTTPException):
        Cases.permission(session, permission)


def test_event_cursor_binds_the_actual_reader_and_authority(setup):
    _, _, session, domain, _ = setup
    value = Cases(domain, None).cursor(session, "case", 0)
    domain.registry.validate("EventCursor", value)
    from ai_support.security import unseal

    decoded = unseal(domain.secret, "case-events-v1", value + "=" * (-len(value) % 4))
    changed = copy.deepcopy(session)
    changed["principal_id"] = "another-person"
    other = Cases(domain, None).cursor(changed, "case", 0)
    assert (
        decoded["scope"]
        != unseal(domain.secret, "case-events-v1", other + "=" * (-len(other) % 4))["scope"]
    )


@pytest.mark.parametrize(
    "creator,member,permissions,source_current,status",
    [
        (True, False, ["case.read"], True, 200),
        (False, True, ["case.read"], True, 200),
        (False, False, ["case.read"], True, 404),
        (True, False, ["chat.use"], True, 404),
        (True, False, ["case.read"], False, 404),
    ],
)
def test_current_case_object_rights_are_independent_of_receipt_permission(
    setup, monkeypatch, creator, member, permissions, source_current, status
):
    _, _, session, domain, _ = setup
    session["project_permissions"]["permissions"] = permissions
    rows = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]
    case = copy.deepcopy(
        next(row["value"] for row in rows if row["definition"] == "Case" and row["expected_valid"])
    )
    case.update(
        case_id="case-object",
        application_project_id="project-case",
        run_id=None,
        investigation_command_id=None,
        steering=None,
        authorization=None,
    )

    class ObjectAuthority:
        def read(self, table, _key, _identity):
            return case if table == "cases" else {"command_id": "original-command"}

        def historical_source(self, _payload):
            if not source_current:
                raise ValueError("Current source authority denied")
            return SimpleNamespace(record={"audience": {"output_audience_id": "stored-audience"}})

    class Membership:
        def execute(self, query, parameters):
            if "FROM aep.case_application_heads" in query:
                return self
            assert "g.application_project_id=%s" in query
            assert parameters[-2] == "stored-audience"
            return self

        def fetchone(self):
            return (1,) if member else None

        def fetchall(self):
            return []

    service = Cases(domain, None)
    monkeypatch.setattr(service, "authority", lambda *_: ObjectAuthority())
    monkeypatch.setattr(
        service,
        "command",
        lambda *_: (
            {"case_id": "case-object"},
            {"actor_principal_id": session["principal_id"] if creator else "another-creator"},
        ),
    )
    if status == 200:
        assert service.get(Membership(), session, "case-object")["case_id"] == "case-object"
    else:
        with pytest.raises(HTTPException) as error:
            service.get(Membership(), session, "case-object")
        assert error.value.status_code == status


@pytest.mark.parametrize(
    "changes",
    [
        {"case_intake": {}},
        {"case_intake": {"schema_version": 1, "registrations": []}},
        {"case_intake": {"schema_version": 1, "registrations": [{}]}, "environment_id": ""},
    ],
)
def test_partial_protected_intake_configuration_fails_before_runtime_creation(changes):
    value = {
        "deployment_id": "release",
        "public_origin": "https://app.example.invalid",
        "contracts_dir": str(ROOT / "docs/contracts"),
        "database_urls": {"application_db": "unused"},
        "database_binding": {"database_name": "application_db"},
        "session_secret": b"x" * 32,
        "kubernetes_runtime": {},
        "recovery_generation_file": "/absent-unused-recovery",
        **changes,
    }
    with pytest.raises(ValueError):
        create_app(value, cancel_event=threading.Event())


def test_source_expiry_during_final_retry_write_cannot_publish_result(setup, monkeypatch):
    _, db, session, domain, _ = setup
    service = Cases(domain, None)
    request = Request(
        {
            "type": "http",
            "headers": [
                (b"idempotency-key", b"case-final-write-123"),
                (b"origin", b"https://app.example.invalid"),
                (b"x-csrf-token", b"csrf"),
            ],
        }
    )
    domain.mutation = lambda *_: "case-final-write-123"
    deadline = NOW + timedelta(seconds=1)

    def admitted(*_args, **_kwargs):
        # The shared receipt owner writes after the Case producer's last check.
        db.now = deadline
        return 202, {"command_id": "command-final"}, "/v1/commands/command-final", deadline

    def current_receipt(*_args):
        if db.now >= deadline:
            raise ValueError("Current source lease expired")
        return {}, {}

    domain.admitted = admitted
    monkeypatch.setattr(service, "authorize_receipt", current_receipt)
    with pytest.raises(HTTPException) as error:
        service.admit(
            db,
            session,
            request,
            {"application_project_id": "project-case", "message": "A ticket"},
            "https://app.example.invalid",
            current_authority=None,  # Replay never consumes new-production authority.
        )
    assert error.value.status_code == 404


def test_current_head_uses_only_read_privileges(setup, monkeypatch):
    rows, db, _, _, authority = setup
    execute = db.execute

    def read_only(query, parameters=None):
        # PostgreSQL requires UPDATE privileges for every row-lock strength.
        # Runtime intentionally cannot publish or replace authority records.
        if "case_registration_heads" in query and re.search(
            r"\bFOR\s+(?:(?:NO\s+KEY|KEY)\s+)?(?:UPDATE|SHARE)\b", query
        ):
            raise InsufficientPrivilege("permission denied for table case_registration_heads")
        return execute(query, parameters)

    monkeypatch.setattr(db, "execute", read_only)
    assert authority.current().registration == CaseWorkflowRegistration.from_mapping(
        rows["observation"]["registration"]
    )
