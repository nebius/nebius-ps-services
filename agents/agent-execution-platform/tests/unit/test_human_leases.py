"""Offline input/diagnostic controls; no fixture supplies SQL or OIDC authority."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace

import pytest
from psycopg import Error

from ai_support import human_leases as owner
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db import human_leases_migration as migration
from ai_support.domain import CurrentAuthorityError
from ai_support.human_lease_records import (
    HumanLeaseError,
    _custody_from_row,
    _floor_from_row,
)

START = datetime(2026, 1, 1, tzinfo=UTC)
END = START + timedelta(hours=1)


@pytest.fixture(scope="module")
def registry():
    return ContractRegistry()


@pytest.fixture
def original(registry):
    raw = canonical_json(
        {
            "tenant_id": "tenant",
            "user_id": "user",
            "lease_id": "a" * 32,
            "identity_provider_id": "provider",
            "provider_revision": 4,
            "authorization_revision": 2,
            "recovery_generation": "recovery",
            "validated_at": "2026-01-01T00:00:00.000000Z",
            "expires_at": "2026-01-01T01:00:00.000000Z",
        }
    )
    return _custody_from_row(
        (
            "tenant",
            "a" * 32,
            "user",
            "b" * 64,
            "c" * 64,
            "login",
            "d" * 64,
            "provider",
            4,
            2,
            "recovery",
            START,
            END,
            END,
            raw,
            sha256(raw).hexdigest(),
        ),
        registry=registry,
    )


class Trap:
    def __getattribute__(self, _name):
        raise AssertionError("untrusted access")

    def __str__(self):
        raise AssertionError("untrusted formatting")


@pytest.mark.parametrize(
    "value", [None, True, 1, b"a" * 64, "a" * 63, "G" * 64, "a\x00", "HOSTILE"]
)
@pytest.mark.parametrize(
    "field",
    ["session_hash", "source_transaction_hash", "source_purpose", "original_id_token_expires_at"],
)
def test_publish_invalid_input_precedes_connection_access(value, field):
    value = Trap() if value == "HOSTILE" else value
    args = dict(
        session_hash="a" * 64,
        source_transaction_hash="b" * 64,
        source_purpose="login",
        original_id_token_expires_at=END,
    )
    args[field] = value
    with pytest.raises(HumanLeaseError, match="^invalid_argument$"):
        owner.publish_created_oidc_session(Trap(), Trap(), **args)


@pytest.mark.parametrize("value", [None, True, 1, b"a" * 32, "", "a" * 31, "G" * 32, "HOSTILE"])
def test_snapshot_invalid_selector_precedes_database(value):
    value = Trap() if value == "HOSTILE" else value
    with pytest.raises(HumanLeaseError, match="^invalid_argument$"):
        owner.read_identity_snapshot(Trap(), Trap(), lease_id=value)


@pytest.mark.parametrize(
    "call",
    [
        lambda: owner.read_browser_original(
            Trap(), Trap(), original_session_hash="bad", application_project_id="p"
        ),
        lambda: owner.read_browser_original(
            Trap(), Trap(), original_session_hash="a" * 64, application_project_id=None
        ),
        lambda: owner.advance_user_lease_floor(Trap(), tenant_id="", user_id="user"),
        lambda: owner.advance_user_lease_floor(Trap(), tenant_id="tenant", user_id=Trap()),
        lambda: owner.publish_created_oidc_session(
            object(),
            object(),
            session_hash="a" * 64,
            source_transaction_hash="b" * 64,
            source_purpose="login",
            original_id_token_expires_at=END,
        ),
    ],
)
def test_scope_and_arguments_do_not_accept_caller_readiness(call):
    with pytest.raises(HumanLeaseError, match="^invalid_argument$"):
        call()


CASES = [
    ("regression", "unavailable", "revision_regression"),
    ("expired", "expired", "expired"),
    ("provider", "revoked", "provider_changed"),
    ("suspended", "revoked", "identity_suspended"),
    ("recovery", "revoked", "recovery_required"),
    ("floor", "revoked", "explicit_revocation"),
]


def diagnose(original, faults):
    principal = (
        1 if "regression" in faults else 3,
        "suspended" if "suspended" in faults else "awaiting_assignment",
        "provider",
        "d" * 64,
    )
    provider = ("disabled" if "provider" in faults else "active", 4)
    floor = _floor_from_row(
        ("tenant", "user", 3, "event", 8) if "floor" in faults else ("tenant", "user", 0, None, 0)
    )
    return owner._diagnosis(
        original,
        END if "expired" in faults else START,
        principal,
        provider,
        "new" if "recovery" in faults else "recovery",
        floor,
    )


@pytest.mark.parametrize("earlier", range(len(CASES)))
@pytest.mark.parametrize("later", range(len(CASES)))
def test_diagnostic_precedence_is_independent_of_fault_combination(original, earlier, later):
    selected = min(earlier, later)
    assert diagnose(original, {CASES[earlier][0], CASES[later][0]}) == CASES[selected][1:]


def test_current_awaiting_assignment_is_data_not_grant(original, registry):
    assert diagnose(original, set()) == ("current", None)
    snapshot = owner._snapshot(
        SimpleNamespace(registry=registry),
        START,
        original,
        "current",
        None,
        (3, "awaiting_assignment", "active", 4, "recovery", 0, None),
    )
    assert snapshot.runtime_qualified is False
    assert snapshot.original_bytes == original.wire_bytes
    with pytest.raises((AttributeError, TypeError)):
        snapshot.runtime_qualified = True


@pytest.mark.parametrize(
    "reason,with_original",
    [
        ("missing_original", False),
        ("invalid_original", False),
        ("missing_current", True),
        ("inconsistent_denial", True),
    ],
)
def test_unavailable_snapshot_redacts_invalid_or_partial_facts(
    original, registry, reason, with_original
):
    snapshot = owner._snapshot(
        SimpleNamespace(registry=registry),
        START,
        original if with_original else None,
        "unavailable",
        reason,
    )
    assert snapshot.original_bytes == (original.wire_bytes if with_original else None)
    assert snapshot.current_principal_authorization_revision is None
    assert snapshot.runtime_qualified is False
    assert "tenant" not in repr(snapshot)


@pytest.mark.parametrize(
    "state,constraint,expected",
    [
        ("23514", "human_lease_capacity", "capacity_exhausted"),
        ("23514", "human_lease_original_fresh", "expired"),
        ("23505", "human_lease_source_session_key", "source_conflict"),
        ("23505", "human_lease_source_transaction_key", "source_conflict"),
        ("23514", "human_lease_source_guard", "unavailable"),
        ("57014", None, "unavailable"),
        ("23505", "unrelated", "unavailable"),
    ],
)
def test_sql_failure_mapping_uses_fixed_state_and_constraint(state, constraint, expected):
    class Failure(Error):
        sqlstate = state

        @property
        def diag(self):
            return SimpleNamespace(constraint_name=constraint)

    @owner._database_errors
    def failing():
        raise Failure("private source value")

    with pytest.raises(HumanLeaseError) as caught:
        failing()
    assert caught.value.code == expected
    assert str(caught.value) == expected
    assert caught.value.__suppress_context__


@pytest.mark.parametrize(
    "value", [datetime.min.replace(tzinfo=UTC), datetime.max.replace(tzinfo=UTC), START]
)
def test_wire_instants_keep_six_digits_and_do_not_use_epoch_floats(value):
    text = owner._wire_time(value)
    assert len(text) == 27
    assert text[:4] == f"{value.year:04d}"
    assert text.endswith(f".{value.microsecond:06d}Z")


@pytest.mark.parametrize(
    "runtime", [None, "", "x';DROP TABLE aep.sessions;--", "A", "x" * 64, "HOSTILE"]
)
def test_migration_runtime_literal_refuses_unsafe_carriers(runtime):
    runtime = Trap() if runtime == "HOSTILE" else runtime
    with pytest.raises(ValueError, match="^human_lease_schema$"):
        migration.function_bodies(runtime)


def test_source_catalog_closure_is_finite_and_runtime_specific():
    bodies = migration.function_bodies("runtime_a")
    assert len(bodies) == 7 and len(migration.TABLES) == 5 and len(migration.TRIGGERS) == 9
    assert set(migration.TABLE_COLUMNS) == set(migration.TABLE_CONSTRAINTS) == set(migration.TABLES)
    for signature, body in bodies.items():
        if signature.split("(")[0] in migration.SECURITY_DEFINERS:
            assert "session_user<>'runtime_a'" in body
            assert body != migration.function_bodies("runtime_b")[signature]
        else:
            assert body == migration.function_bodies("runtime_b")[signature]
    assert len({name for _, name, _, _, _ in migration.TRIGGERS}) == 9


@pytest.mark.parametrize("seconds", [1, 3599, 3600, 3601, 86400])
def test_callback_expiry_uses_exact_integer_token_and_original_validation_ceiling(seconds):
    from ai_support.auth import _session_times

    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    now = START.replace(microsecond=123456)
    signed = (START - epoch).days * 86400 + seconds
    token, expires = _session_times(signed, now)
    assert token == START + timedelta(seconds=seconds)
    assert expires == min(token, now + timedelta(seconds=3600))
    assert expires <= token and expires - now <= timedelta(seconds=3600)


@pytest.mark.parametrize("signed", [True, 1.0, None, "1", 10**100, -(10**100), 0])
def test_callback_refuses_unrepresentable_or_expired_signed_exp(signed):
    from fastapi import HTTPException

    from ai_support.auth import _session_times

    with pytest.raises(HTTPException) as error:
        _session_times(signed, START)
    assert error.value.status_code == 400


def test_callback_expiry_at_datetime_upper_boundary_does_not_add_past_endpoint():
    from ai_support.auth import _session_times

    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    ceiling = datetime.max.replace(tzinfo=UTC, microsecond=0)
    elapsed = ceiling - epoch
    signed = elapsed.days * 86400 + elapsed.seconds
    assert _session_times(signed, ceiling - timedelta(seconds=1)) == (ceiling, ceiling)


def test_wrong_connection_carrier_does_not_invoke_identity_hooks():
    with pytest.raises(HumanLeaseError, match="^invalid_argument$"):
        owner.publish_created_oidc_session(
            Trap(),
            Trap(),
            session_hash="a" * 64,
            source_transaction_hash="b" * 64,
            source_purpose="login",
            original_id_token_expires_at=END,
        )


@pytest.fixture
def admin_reader(monkeypatch, original, registry):
    """Inert owner-boundary doubles, not genuine session or SQL authority."""
    state = SimpleNamespace(
        queries=[],
        checks=[],
        access="active",
        project_status="active",
        permissions=frozenset({"project.knowledge.manage"}),
        fail_at=None,
        failure=None,
        original_missing=False,
        source_matches=True,
        corrupt=False,
        now=START + timedelta(minutes=1),
    )
    domain = SimpleNamespace(registry=registry)
    db = SimpleNamespace()

    def scope(actual, actual_domain):
        assert actual is db and actual_domain is domain
        return original.tenant_id, original.user_id

    def authority(actual, tenant, session, project, *, content):
        assert actual is db
        assert (tenant, session, project) == ("tenant", "b" * 64, "project")
        state.checks.append(content)
        if content and state.project_status == "suspended":
            raise CurrentAuthorityError("denied", 403)
        failed = len(state.checks) == state.fail_at
        if failed and isinstance(state.failure, CurrentAuthorityError):
            raise state.failure
        access = (
            state.failure
            if failed and state.failure in {"suspended", "awaiting_assignment"}
            else state.access
        )
        permissions = frozenset() if failed and state.failure == "permission" else state.permissions
        return SimpleNamespace(access_state=access, project_permissions=permissions)

    def execute(query, parameters=()):
        state.queries.append((query, parameters))
        if query == "SELECT clock_timestamp()":
            return SimpleNamespace(fetchone=lambda: (state.now,))
        if query.startswith("SELECT " + owner._COLUMNS + " FROM aep.human_identity_leases"):
            assert parameters == ("tenant", "b" * 64)
            row = tuple(getattr(original, column) for column in owner._COLUMNS.split(","))
            if state.corrupt:
                row = (*row[:-1], "f" * 64)
            return SimpleNamespace(fetchone=lambda: None if state.original_missing else row)
        assert query.startswith("SELECT s.principal_id=") and "aep.human_lease_audit" in query
        assert parameters[-2:] == ("tenant", "b" * 64)
        return SimpleNamespace(fetchone=lambda: (state.source_matches,))

    db.execute = execute
    domain.current_project_authority = authority
    monkeypatch.setattr(owner, "_scope", scope)
    return state, db, domain


@pytest.mark.parametrize("project_status", ["active", "suspended"])
def test_corpus_admin_metadata_preserves_browser_content_gate(
    admin_reader, original, project_status
):
    state, db, domain = admin_reader
    state.project_status = project_status
    arguments = dict(original_session_hash="b" * 64, application_project_id="project")
    if project_status == "suspended":
        with pytest.raises(CurrentAuthorityError):
            owner.read_browser_original(db, domain, **arguments)
        assert state.checks == [True]
    else:
        assert owner.read_browser_original(db, domain, **arguments) == original.wire_bytes
        assert state.checks == [True, True]
    state.checks.clear()
    state.queries.clear()
    assert owner.read_corpus_grant_admin_original(db, domain, **arguments) == original.wire_bytes
    assert state.checks == [False, False]
    assert len(state.queries) == 3 and all(query.startswith("SELECT") for query, _ in state.queries)


@pytest.mark.parametrize("phase", [1, 2])
@pytest.mark.parametrize("failure", ["permission", "suspended", "awaiting_assignment"])
def test_corpus_admin_requires_explicit_management_and_active_principal_each_time(
    admin_reader, phase, failure
):
    state, db, domain = admin_reader
    state.fail_at, state.failure = phase, failure
    with pytest.raises(HumanLeaseError, match="^unavailable$"):
        owner.read_corpus_grant_admin_original(
            db, domain, original_session_hash="b" * 64, application_project_id="project"
        )
    assert state.checks == [False] * phase
    assert len(state.queries) == (0 if phase == 1 else 2)


@pytest.mark.parametrize("phase", [1, 2])
@pytest.mark.parametrize("outcome", ["denied", "expired", "unavailable"])
def test_corpus_admin_propagates_current_owner_refusal_without_return_or_activity(
    admin_reader, phase, outcome
):
    state, db, domain = admin_reader
    error = CurrentAuthorityError(outcome)
    state.fail_at, state.failure = phase, error
    with pytest.raises(CurrentAuthorityError) as caught:
        owner.read_corpus_grant_admin_original(
            db, domain, original_session_hash="b" * 64, application_project_id="project"
        )
    assert caught.value is error
    assert state.checks == [False] * phase
    assert all(query.startswith("SELECT") for query, _ in state.queries)
    assert len(state.queries) == (0 if phase == 1 else 2)


@pytest.mark.parametrize("fault", ["original_missing", "source_matches", "corrupt", "expired"])
def test_corpus_admin_requires_exact_original_source_custody_and_final_expiry(admin_reader, fault):
    state, db, domain = admin_reader
    if fault == "expired":
        state.now = END
    else:
        setattr(state, fault, fault != "source_matches")
    with pytest.raises(
        HumanLeaseError, match="^" + ("expired" if fault == "expired" else "unavailable") + "$"
    ):
        owner.read_corpus_grant_admin_original(
            db, domain, original_session_hash="b" * 64, application_project_id="project"
        )
    assert state.checks == ([False, False] if fault == "expired" else [False])


@pytest.mark.parametrize(
    "permissions", [set(), {"project.access.manage"}, {"project.knowledge.read"}]
)
def test_corpus_admin_does_not_infer_management_from_other_permissions(admin_reader, permissions):
    state, db, domain = admin_reader
    state.permissions = frozenset(permissions)
    with pytest.raises(HumanLeaseError, match="^unavailable$"):
        owner.read_corpus_grant_admin_original(
            db, domain, original_session_hash="b" * 64, application_project_id="project"
        )
    assert state.checks == [False] and state.queries == []


@pytest.mark.parametrize(
    "field,value", [("original_session_hash", "bad"), ("application_project_id", None)]
)
def test_corpus_admin_invalid_selectors_precede_connection(field, value):
    arguments = dict(original_session_hash="b" * 64, application_project_id="project")
    arguments[field] = value
    with pytest.raises(HumanLeaseError, match="^invalid_argument$"):
        owner.read_corpus_grant_admin_original(Trap(), Trap(), **arguments)


def test_corpus_admin_requires_existing_runtime_connection_scope():
    with pytest.raises(HumanLeaseError, match="^invalid_argument$"):
        owner.read_corpus_grant_admin_original(
            object(), Trap(), original_session_hash="b" * 64, application_project_id="project"
        )


@pytest.mark.parametrize("option", ["content", "purpose", "activity"])
def test_corpus_admin_has_no_caller_selectable_mode(option):
    with pytest.raises(TypeError):
        owner.read_corpus_grant_admin_original(
            Trap(),
            Trap(),
            original_session_hash="b" * 64,
            application_project_id="project",
            **{option: True},
        )
