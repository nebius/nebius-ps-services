"""Audience derivation and bootstrap metadata; no deployment qualification."""

import copy
import hashlib
import json
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.pq import TransactionStatus

from ai_support import domain as domain_module
from ai_support.access import audience_migration, audiences
from ai_support.access.principals import resolve_permissions
from ai_support.contracts import DATA, ContractRegistry, canonical_json
from ai_support.domain import Domain
from ai_support.login_freshness import CurrentSession


def test_new_project_bootstrap_has_matching_initial_membership_metadata():
    domain = Domain.__new__(Domain)
    domain.registry = ContractRegistry()
    domain.roles = {
        row["role_id"]: row
        for row in json.loads((DATA / "current-human-access.json").read_text())["builtin_roles"]
    }
    domain.access_change = Mock()
    connection = Mock()
    status, receipt, _ = domain.create_project(
        connection,
        {"tenant_id": "tenant-a", "principal_id": "person-a"},
        {"display_name": "Audience project"},
        "a" * 64,
    )
    assert status == 202
    calls = connection.execute.call_args_list
    membership = next(
        call for call in calls if call.args[0].startswith("INSERT INTO aep.group_memberships")
    )
    metadata = [
        call
        for call in calls
        if call.args[0].startswith("INSERT INTO aep.access_membership_revisions")
    ]
    assert len(metadata) == 1
    assert metadata[0].args[1] == (
        "tenant-a",
        receipt["application_project_id"],
        membership.args[1][1],
        "person-a",
    )
    assert "1)" in metadata[0].args[0]
    assert "ON CONFLICT" not in metadata[0].args[0]
    assert calls.index(membership) < calls.index(metadata[0])
    assert domain.access_change.call_count == 1


def packaged_roles():
    return {
        r["role_id"]: r
        for r in json.loads((DATA / "current-human-access.json").read_text())["builtin_roles"]
    }


@pytest.mark.parametrize("active", [True, False])
def test_shared_permission_policy_preserves_scope_unknown_roles_and_visibility(active):
    roles = {
        "tenant": {"scope": "tenant", "permissions": ["tenant.access.manage"]},
        "reader": {"scope": "project", "permissions": ["case.read"]},
        "writer": {"scope": "project", "permissions": ["case.create"]},
        "empty": {"scope": "project", "permissions": []},
    }
    grants = [
        ("tenant", None),
        ("tenant", "wrong"),
        ("reader", None),
        ("unknown", "unknown"),
        ("reader", "one"),
        ("writer", "one"),
        ("reader", "two"),
        ("empty", "visible"),
    ]
    original = copy.deepcopy((roles, grants))
    assert resolve_permissions(roles, grants, active=active) == (
        (
            {"tenant.access.manage"},
            {"one": {"case.read", "case.create"}, "two": {"case.read"}},
        )
        if active
        else (set(), {})
    )
    assert (roles, grants) == original


def test_administration_is_not_implicit_content_permission():
    governance, projects = resolve_permissions(
        packaged_roles(), [("project-administrator", "project")], active=True
    )
    assert not governance and "project.access.manage" in projects["project"]
    assert "case.read" not in projects["project"]
    _, content = resolve_permissions(packaged_roles(), [("user", "project")], active=True)
    assert "case.read" in content["project"]


@pytest.mark.parametrize(
    "state,selected,resource",
    [
        ("active", None, False),
        ("active", "one", False),
        ("active", "empty", False),
        ("active", None, True),
        ("awaiting_assignment", None, False),
        ("awaiting_assignment", None, True),
        ("awaiting_assignment", "one", False),
    ],
)
def test_domain_session_keeps_permission_and_resource_projection_semantics(
    monkeypatch, state, selected, resource
):
    # Authentication is independently covered by the unchanged session-authority
    # suite. This controls only its returned current access state and SQL grants.
    monkeypatch.setattr(domain_module, "unseal", lambda *_: {"tenant_id": "tenant"})
    db = Mock()
    db.transaction.side_effect = nullcontext
    now = datetime.now(UTC)
    grants = [
        ("tenant", None),
        ("tenant", "wrong"),
        ("reader", "one"),
        ("reader", None),
        ("empty", "empty"),
        ("unknown", "unknown"),
    ]

    def execute(query, params=()):
        query = str(query)
        if query.startswith("SELECT current_setting"):
            return Rows([(None, None, None)])
        if query == "SELECT clock_timestamp()":
            return Rows([(now,)])
        if query.startswith("SELECT idle_expires_at FROM aep.session_activity"):
            return Rows([(now + timedelta(minutes=30),)])
        if query.startswith("SELECT s.principal_id"):
            return Rows(
                [
                    (
                        "person",
                        "provider",
                        now + timedelta(hours=1),
                        now,
                        "Name",
                        state,
                        "Tenant",
                        3,
                        "tenant-slug",
                    )
                ]
            )
        if query.startswith("SELECT a.role_id"):
            return Rows(grants)
        if query.startswith("SELECT record FROM aep.access_projects"):
            return Rows([({"status": "active", "authorization_revision": 4},)])
        if query.startswith("Composed("):
            return Rows([("one",)] if params[1] == "one" else [])
        return Rows()

    db.execute.side_effect = execute
    owner = Domain.__new__(Domain)
    owner.pool = SimpleNamespace(connection=lambda: nullcontext(db))
    owner.secret, owner.identity = bytes(32), {}
    owner.registry = Mock()
    owner.resolve_current_session = Mock(
        return_value=CurrentSession(
            "tenant",
            "person",
            "a" * 64,
            "provider",
            1,
            2,
            "recovery",
            "https://issuer.example.invalid",
            "subject",
            now + timedelta(hours=1),
        )
    )
    owner.roles = {
        "tenant": {"scope": "tenant", "permissions": ["tenant.access.manage"]},
        "reader": {"scope": "project", "permissions": ["case.read"]},
        "empty": {"scope": "project", "permissions": []},
    }
    call = owner.session(
        SimpleNamespace(cookies={"__Host-aep-session": "opaque"}),
        project=selected,
        resource=("case", "case-id") if resource else None,
        activity=False,  # Projection coverage keeps the real idle-expiry check.
    )
    if (state != "active" and (selected or resource)) or selected == "empty":
        with pytest.raises(HTTPException) as rejected, call:
            pytest.fail("Unassigned principal acquired a selected project")
        assert rejected.value.status_code == 404
    else:
        with call as (_, view, visible):
            assert visible == ({"one"} if state == "active" else set())
            assert view["governance_permissions"] == (
                ["tenant.access.manage"] if state == "active" else []
            )
            project = "one" if resource else selected
            assert view["project_permissions"] == (
                {
                    "application_project_id": project,
                    "authorization_revision": 4,
                    "permissions": ["case.read"] if project == "one" else [],
                }
                if project
                else None
            )
    owner.resolve_current_session.assert_called_once()


def member(identity="person", **changes):
    value = dict(
        user=identity,
        membership=1,
        retained=1,
        principal=0,
        state="active",
        provider="provider",
        provider_state="active",
        provider_revision=1,
        issuer="https://issuer.example.invalid",
        provider_issuer="https://issuer.example.invalid",
        eligible=True,
    )
    value.update(changes)
    return tuple(value.values())


class Rows:
    def __init__(self, rows=(), count=1):
        self.rows, self.rowcount = rows, count

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class Store:
    """Finite SQL boundary model. Real lock/privilege/RLS proof is integration-only."""

    def __init__(self):
        self.info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        self.calls, self.writes, self.commits = [], [], []
        self.depth, self.phase = 0, 0
        self.epoch, self.group = 0, 1
        self.role = "migration"
        self.project = dict(
            tenant_id="tenant",
            application_project_id="project",
            display_name="Project",
            status="provisioning",
            revision=0,
            authorization_revision=0,
            creation_receipt_id="creation",
            execution_binding_id=None,
            blocking_codes=[],
        )
        self.members = [member()]
        self.record = None
        self.on_exclusive = lambda: None
        self.on_capture_commit = lambda: None
        self.write_failure = False
        self.rowcount = 1

    @contextmanager
    def transaction(self):
        outer = self.depth == 0
        original = copy.deepcopy(self.record)
        self.depth += 1
        self.info.transaction_status = TransactionStatus.INTRANS
        try:
            yield self
        except BaseException:
            self.record = original
            raise
        else:
            if outer:
                self.commits.append(self.phase)
                if self.phase == 1:
                    self.on_capture_commit()
        finally:
            self.depth -= 1
            if outer:
                self.info.transaction_status = TransactionStatus.IDLE

    def execute(self, query, params=()):
        query = str(query)
        self.calls.append((query, params))
        if query.startswith("SELECT current_user"):
            return Rows([(self.role, "application_db", *(False,) * 6)])
        if query.startswith("SELECT rolcanlogin"):
            return Rows([(False,) * 7])
        if query.startswith("SELECT pg_get_userbyid"):
            return Rows([("owner",)])
        if query.startswith("SELECT current_setting"):
            return Rows([(None, None, None)])
        if query.startswith("SELECT authorization_revision"):
            self.phase += 1
            if "FOR UPDATE" in query:
                self.on_exclusive()
            return Rows([] if self.epoch is None else [(self.epoch,)])
        if query.startswith("SELECT record FROM aep.access_projects"):
            return Rows([] if self.project is None else [(copy.deepcopy(self.project),)])
        if query.startswith("SELECT revision FROM aep.groups"):
            return Rows([] if self.group is None else [(self.group,)])
        if query.startswith("SELECT DISTINCT role_id FROM aep.role_assignments"):
            assert params == ("tenant", "project")
            return Rows([("user",), ("project-administrator",)])
        if query.startswith("SELECT m.user_id"):
            assert "LEFT JOIN aep.access_membership_revisions" in query
            assert (
                "g.application_project_id IS NULL OR g.application_project_id=a.application_project_id"
                in query
            )
            assert "LIMIT 101" in query
            assert params[0] == params[2] == "project" and params[3:] == ("tenant", "group")
            assert "project-administrator" not in params[1] and "user" in params[1]
            return Rows(copy.deepcopy(self.members[:101]))
        if query.startswith("SELECT revision,record,canonical_bytes"):
            return Rows([self.record] if self.record else [])
        if query == "SELECT clock_timestamp()":
            return Rows([(datetime(2026, 12, 4, tzinfo=UTC),)])
        if query.startswith(("INSERT INTO", "UPDATE aep")):
            self.writes.append((query, params))
            if query.startswith("INSERT"):
                revision, record, raw, digest = params[3:]
            else:
                revision, record, raw, digest = params[:4]
            self.record = (revision, copy.deepcopy(record.obj), raw, digest)
            if self.write_failure:
                raise psycopg.IntegrityError("private database detail must not escape")
            return Rows(count=self.rowcount)
        assert query.startswith(("SET LOCAL", "Composed(", "SELECT set_config")), query
        return Rows()


@pytest.fixture
def inputs(tmp_path):
    recovery = tmp_path / "recovery.json"
    recovery.write_text('{"recovery_generation":"generation"}')
    recovery.chmod(0o600)
    binding = {
        "database_name": "application_db",
        "cluster_binding_id": "cluster",
        "owner_role": "owner",
        "runtime_role": "runtime",
        "migration_role": "migration",
        "runtime_secret_ref": "secret://runtime",
        "migration_secret_ref": "secret://migration",
        "runtime_database_access": ["application_db"],
        "migration_database_access": ["application_db"],
        "migration_ledger": "aep.schema_migrations",
        "pool_limit": 2,
        "object_namespace": "application-artifacts",
    }
    audiences.validate_binding(binding)
    return binding, recovery


def publish(store, inputs, expected=None, **scope):
    binding, recovery = inputs
    return audiences.publish_case_audience(
        store,
        binding,
        tenant_id="tenant",
        application_project_id="project",
        output_audience_id="group",
        expected_revision=expected,
        recovery_file=recovery,
        **scope,
    )


@pytest.mark.parametrize("count", [1, 100])
def test_complete_snapshot_publishes_only_canonical_projection_after_two_commits(inputs, count):
    store = Store()
    store.members = [member(f"person-{i:03d}") for i in reversed(range(count))]
    before = copy.deepcopy((store.epoch, store.project, store.group, store.members))
    record = publish(store, inputs)
    assert store.commits == [1, 2] and store.info.transaction_status == TransactionStatus.IDLE
    locks = [query for query, _ in store.calls if query.startswith("SELECT authorization_revision")]
    assert locks[0].endswith("FOR SHARE") and locks[1].endswith("FOR UPDATE")
    assert record["revision"] == 1 and record["tenant_authorization_revision"] == 0
    assert len(record["members"]) == count
    assert [row["principal_id"] for row in record["members"]] == sorted(
        row[0] for row in store.members
    )
    assert store.record[2] == canonical_json(record)
    assert store.record[3] == hashlib.sha256(store.record[2]).hexdigest()
    assert len(store.writes) == 1 and store.writes[0][0].startswith(
        "INSERT INTO aep.case_audience_projections"
    )
    assert (store.epoch, store.project, store.group, store.members) == before
    record["members"].clear()
    assert len(store.record[1]["members"]) == count


def test_equivalent_refresh_advances_only_projection_revision(inputs):
    store = Store()
    first = publish(store, inputs)
    second = publish(store, inputs, 1)
    assert second == {**first, "revision": 2}
    assert store.epoch == 0 and store.members == [member()] and store.group == 1
    assert len(store.writes) == 2
    assert store.writes[-1][0].startswith("UPDATE aep.case_audience_projections")
    assert store.writes[-1][1][-1] == 1


@pytest.mark.parametrize("rows", [[], [member(str(i)) for i in range(101)], [member(), member()]])
def test_empty_overflow_duplicate_inventory_denied_without_filtering(inputs, rows):
    store = Store()
    store.members = rows
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs)
    assert not store.writes


@pytest.mark.parametrize(
    "change",
    [
        {"retained": None},
        {"retained": 2},
        {"membership": True},
        {"membership": 0},
        {"principal": -1},
        {"principal": True},
        {"state": "suspended"},
        {"state": "awaiting_assignment"},
        {"provider": None},
        {"provider_state": None},
        {"provider_state": "disabled"},
        {"provider_revision": 0},
        {"issuer": "https://stale.example.invalid"},
        {"issuer": None},
        {"eligible": False},
        {"eligible": 1},
        {"user": ""},
    ],
)
def test_any_ineligible_member_refuses_whole_audience(inputs, change):
    store = Store()
    store.members.append(member("bad", **change))
    with pytest.raises(
        audiences.AudiencePublicationError, match="^Case audience publication refused$"
    ):
        publish(store, inputs)
    assert not store.writes and store.record is None


@pytest.mark.parametrize(
    "field,value",
    [("epoch", None), ("epoch", True), ("group", None), ("group", 0), ("project", None)],
)
def test_missing_scope_or_invalid_revision_denied(inputs, field, value):
    store = Store()
    setattr(store, field, value)
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs)
    assert not store.writes


@pytest.mark.parametrize(
    "change",
    [
        {"tenant_id": "other"},
        {"application_project_id": "other"},
        {"status": "suspended"},
        {"authorization_revision": True},
        {"extra": "unexpected"},
    ],
)
def test_project_scope_and_contract_fail_closed(inputs, change):
    store = Store()
    store.project.update(change)
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs)
    assert not store.writes


@pytest.mark.parametrize(
    "field,value",
    [
        ("epoch", 1),
        ("group", 2),
        ("members", [member(principal=1)]),
        ("members", [member(membership=2, retained=2)]),
        ("members", [member(provider_revision=2)]),
        ("members", [member(provider="other")]),
        ("members", [member(), member("added")]),
        ("members", [member(eligible=False)]),
    ],
)
def test_original_capture_is_not_rebased_after_interphase_drift(inputs, field, value):
    store = Store()
    store.on_exclusive = lambda: setattr(store, field, value)
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs)
    assert store.commits == [1] and not store.writes


@pytest.mark.parametrize("replacement", ["replacement", "generation"])
def test_recovery_generation_or_exact_file_identity_drift_between_phases_refuses(
    inputs, replacement
):
    store = Store()
    store.on_capture_commit = lambda: inputs[1].write_text(
        json.dumps({"recovery_generation": replacement})
    )
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs)
    assert not store.writes


@pytest.mark.parametrize("expected", [True, 0, -1, 1.0, "1", audiences.MAX_INTEGER])
def test_exact_cas_integer_validation_precedes_database(inputs, expected):
    store = Store()
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs, expected)
    assert not store.calls


def test_absent_and_stale_cas_never_publish(inputs):
    store = Store()
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs, 1)
    first = publish(store, inputs)
    for expected in (None, 2):
        with pytest.raises(audiences.AudiencePublicationError):
            publish(store, inputs, expected)
    assert store.record[1] == first and len(store.writes) == 1


def test_corrupt_existing_record_is_not_silently_repaired(inputs):
    store = Store()
    publish(store, inputs)
    store.record = (*store.record[:2], b"wrong", store.record[3])
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs, 1)
    assert len(store.writes) == 1


@pytest.mark.parametrize("existing", [False, True])
def test_write_failure_rolls_back_and_sanitizes_database_details(inputs, existing):
    store = Store()
    if existing:
        publish(store, inputs)
    before = copy.deepcopy(store.record)
    store.write_failure = True
    with pytest.raises(
        audiences.AudiencePublicationError, match="^Case audience publication refused$"
    ) as error:
        publish(store, inputs, 1 if existing else None)
    assert error.value.__cause__ is None and store.record == before


def test_runtime_identity_cannot_assume_publisher_authority(inputs):
    store = Store()
    store.role = "runtime"
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs)
    assert not store.writes and store.phase == 0


def test_nested_caller_transaction_cannot_retain_capture_locks(inputs):
    store = Store()
    with store.transaction():
        with pytest.raises(audiences.AudiencePublicationError):
            publish(store, inputs)
        assert not store.calls


def test_final_transaction_deadline_rolls_back_publication(inputs, monkeypatch):
    store = Store()
    ticks = iter([0, 0, 0, 11])
    monkeypatch.setattr(audiences.time, "monotonic", lambda: next(ticks))
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs)
    assert store.record is None and len(store.writes) == 1 and store.commits == [1]


def test_protected_recovery_input_is_loaded_before_any_database_effect(inputs):
    store = Store()
    inputs[1].chmod(0o666)
    with pytest.raises(audiences.AudiencePublicationError):
        publish(store, inputs)
    assert not store.calls


class MigrationStore:
    def __init__(self):
        self.versions = {27}
        self.owner = (True, True, True)
        self.foreign_keys = [
            (
                "original_group_fk",
                ["tenant_id", "application_project_id", "output_audience_id"],
                ["tenant_id", "application_project_id", "group_id"],
                True,
                True,
                False,
                False,
                "a",
                "a",
                "s",
            )
        ]
        self.guard = (
            audience_migration._PREVIOUS_GUARD,
            True,
            "plpgsql",
            True,
            False,
            "v",
            False,
            False,
            "u",
            None,
        )
        self.statements = []

    def execute(self, statement):
        statement = statement if isinstance(statement, str) else statement.as_string()
        self.statements.append(statement)
        if "WHERE version=" in statement:
            version = int(statement.rsplit("=", 1)[1])
            return Rows([(version,)] if version in self.versions else [])
        if "FROM pg_class" in statement:
            return Rows([self.owner])
        if "FROM pg_constraint" in statement:
            return Rows(self.foreign_keys)
        if "FROM pg_proc" in statement:
            return Rows([self.guard] if self.guard else [])
        return Rows()


def migrate(store):
    from psycopg import sql

    audience_migration.migrate_case_audiences(
        store, sql.Identifier("aep", "application_migrations"), "runtime"
    )


def test_migration29_requires27_without_inventing_reserved28():
    store = MigrationStore()
    store.versions.clear()
    with pytest.raises(ValueError, match="migration 27"):
        migrate(store)
    assert len(store.statements) == 2
    store = MigrationStore()
    migrate(store)
    assert store.statements[-1].endswith("VALUES (29)")
    assert not any("28" in statement for statement in store.statements)


def test_migration29_reuses_exact27_body_and_replaces_only_live_group_fk():
    import ast
    import inspect

    from ai_support.cases.migration import migrate_cases

    source = ast.parse(inspect.getsource(migrate_cases))
    create = next(
        node.value
        for node in ast.walk(source)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and "CREATE FUNCTION aep.case_authority_guard()" in node.value
    )
    original = (
        create.split("CREATE FUNCTION aep.case_authority_guard()", 1)[1].split("$$", 2)[1].strip()
    )
    assert original == audience_migration._PREVIOUS_GUARD
    store = MigrationStore()
    migrate(store)
    writes = [
        statement
        for statement in store.statements
        if statement.startswith(
            ("ALTER", "CREATE", "INSERT", "UPDATE", "DELETE", "GRANT", "REVOKE")
        )
    ]
    assert len(writes) == 3
    assert writes[0].startswith("CREATE OR REPLACE FUNCTION aep.case_authority_guard()")
    assert (
        writes[1] == 'ALTER TABLE aep.case_audience_projections DROP CONSTRAINT "original_group_fk"'
    )
    assert "SECURITY DEFINER" not in writes[0] and "CREATE TRIGGER" not in writes[0]
    assert (
        original.replace(
            audience_migration._TENANT_LOCK,
            audience_migration._TENANT_LOCK + audience_migration._AUDIENCE_CHECK,
            1,
        ).replace("'", "''")
        in writes[0]
    )


def test_migration29_repeat_is_exact_noop():
    store = MigrationStore()
    store.versions.add(29)
    migrate(store)
    assert len(store.statements) == 1


@pytest.mark.parametrize(
    "fault",
    [
        "wrong-owner",
        "rls-off",
        "missing-fk",
        "duplicate-fk",
        "wrong-columns",
        "cascade",
        "deferred",
        "unvalidated",
        "changed-body",
        "definer",
        "missing-guard",
    ],
)
def test_migration29_refuses_unknown_predecessor_before_ddl(fault):
    store = MigrationStore()
    if fault == "wrong-owner":
        store.owner = (False, True, True)
    elif fault == "rls-off":
        store.owner = (True, False, True)
    elif fault == "missing-fk":
        store.foreign_keys = []
    elif fault == "duplicate-fk":
        store.foreign_keys *= 2
    elif fault in {"wrong-columns", "cascade", "deferred", "unvalidated"}:
        row = list(store.foreign_keys[0])
        index, value = {
            "wrong-columns": (1, ["tenant_id", "application_project_id", "other"]),
            "cascade": (8, "c"),
            "deferred": (5, True),
            "unvalidated": (3, False),
        }[fault]
        row[index] = value
        store.foreign_keys = [tuple(row)]
    elif fault == "changed-body":
        store.guard = ("BEGIN RETURN NEW; END", *store.guard[1:])
    elif fault == "definer":
        store.guard = (*store.guard[:4], True, *store.guard[5:])
    else:
        store.guard = None
    with pytest.raises(ValueError):
        migrate(store)
    assert not any(
        statement.startswith(("ALTER", "CREATE", "INSERT", "UPDATE", "DELETE", "GRANT", "REVOKE"))
        for statement in store.statements
    )
