"""Original OIDC lease custody and current SQL facts, never work authorization."""

from datetime import timedelta
from functools import wraps
from hashlib import sha256

from psycopg import Connection, Error
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json
from ai_support.db.binding import check_identity
from ai_support.db.human_leases_migration import denial_select, event_expression
from ai_support.domain import Domain, identifier
from ai_support.human_lease_records import (
    HumanLeaseError,
    _custody_from_row,
    _enum,
    _floor_from_row,
    _hex,
    _instant,
    _integer,
    _snapshot_from_fields,
    _text,
    _validate_original,
)

_COLUMNS = (
    "tenant_id,lease_id,user_id,source_session_hash,source_transaction_hash,source_purpose,"
    "principal_binding_sha256,identity_provider_id,provider_revision,authorization_revision,"
    "recovery_generation,validated_at,expires_at,original_id_token_expires_at,wire_bytes,wire_sha256"
)
_BINDING = (
    "CASE WHEN octet_length(issuer) BETWEEN 1 AND 32768 "
    "AND octet_length(subject) BETWEEN 1 AND 32768 THEN CASE WHEN octet_length(jsonb_build_array(tenant_id,identity_provider_id,issuer,subject)::text)<=262144 "
    "THEN encode(sha256(convert_to(jsonb_build_array(tenant_id,identity_provider_id,issuer,subject)::text,'UTF8')),'hex') END END"
)


def _database_errors(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except Error as error:
            constraint = error.diag.constraint_name
            code = "unavailable"
            if error.sqlstate == "23514":
                code = {
                    "human_lease_original_fresh": "expired",
                    "human_lease_capacity": "capacity_exhausted",
                }.get(constraint, code)
            elif error.sqlstate == "23505" and constraint in (
                "human_lease_source_session_key",
                "human_lease_source_transaction_key",
            ):
                code = "source_conflict"
            # The caller's failed transaction is deliberately left failed.
            raise HumanLeaseError(code) from None

    return guarded


def _require(condition, code="invalid_argument"):
    if not condition:
        raise HumanLeaseError(code)


def _scope(db, domain=None):
    _require(type(db) is Connection and db.info.transaction_status == TransactionStatus.INTRANS)
    if domain is not None:
        _require(type(domain) is Domain)
        try:
            check_identity(db, domain.pool.binding, "runtime")
        except ValueError:
            raise HumanLeaseError("invalid_argument") from None
    row = db.execute(
        "SELECT current_setting('aep.tenant_id',true),current_setting('aep.principal_id',true)"
    ).fetchone()
    _require(type(row) is tuple and len(row) == 2)
    return _text(row[0]), _text(row[1])


def _clock(db):
    try:
        return _instant(db.execute("SELECT clock_timestamp()").fetchone()[0])
    except (HumanLeaseError, TypeError, IndexError):
        raise HumanLeaseError("unavailable") from None


def _wire_time(value):
    value = _instant(value)
    return f"{value.year:04d}-{value.month:02d}-{value.day:02d}T{value.hour:02d}:{value.minute:02d}:{value.second:02d}.{value.microsecond:06d}Z"


def _custody(row, domain):
    try:
        return _custody_from_row(row, registry=domain.registry)
    except HumanLeaseError:
        raise HumanLeaseError("unavailable") from None


def _get_original(db, tenant, lease):
    return db.execute(
        "SELECT " + _COLUMNS + " FROM aep.human_identity_leases WHERE tenant_id=%s AND lease_id=%s",
        (tenant, lease),
    ).fetchone()


def _source_matches(db, original):
    # Browser logout/idle is intentionally absent from this immutable source join.
    return db.execute(
        "SELECT s.principal_id=%s AND s.identity_provider_id=%s AND s.provider_revision=%s "
        "AND s.validated_at=%s AND s.expires_at=%s "
        "AND s.authentication_metadata->'authorization_revision'=to_jsonb(%s::bigint) "
        "AND s.authentication_metadata->'recovery_generation'=to_jsonb(%s::text) "
        "AND a.record=o.record AND a.record=" + event_expression("l.") + " AND l.wire_sha256=%s "
        "FROM aep.sessions s JOIN aep.human_lease_audit a ON a.tenant_id=s.tenant_id AND a.lease_id=%s "
        "JOIN aep.human_lease_outbox o ON (o.tenant_id,o.lease_id)=(a.tenant_id,a.lease_id) "
        "JOIN aep.human_identity_leases l ON (l.tenant_id,l.lease_id)=(a.tenant_id,a.lease_id) "
        "WHERE s.tenant_id=%s AND s.session_hash=%s",
        (
            original.user_id,
            original.identity_provider_id,
            original.provider_revision,
            original.validated_at,
            original.expires_at,
            original.authorization_revision,
            original.recovery_generation,
            original.wire_sha256,
            original.lease_id,
            original.tenant_id,
            original.source_session_hash,
        ),
    ).fetchone() == (True,)


def _publication_storage_matches(db, original):
    return db.execute(
        "SELECT 1 FROM aep.human_lease_budgets b JOIN aep.human_lease_revocation_floors f USING(tenant_id) "
        "WHERE b.tenant_id=%s AND f.user_id=%s AND b.original_count>0 AND b.charged_bytes>0 "
        "AND f.minimum_authorization_revision<=%s",
        (original.tenant_id, original.user_id, original.authorization_revision),
    ).fetchone() == (1,)


@_database_errors
def publish_created_oidc_session(
    db,
    domain,
    *,
    session_hash,
    source_transaction_hash,
    source_purpose,
    original_id_token_expires_at,
):
    """Called only by the actual verified code callback, inside its transaction."""
    _hex(session_hash)
    _hex(source_transaction_hash)
    _enum(source_purpose, ("login", "sensitive_reauthentication"))
    token_expiry = _instant(original_id_token_expires_at)
    _require(token_expiry.microsecond == 0)
    tenant, _ = _scope(db, domain)
    _require(
        db.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (tenant,)
        ).fetchone()
        is not None,
        "unavailable",
    )
    session = db.execute(
        "SELECT principal_id,identity_provider_id,provider_revision,validated_at,expires_at,authentication_metadata,revoked "
        "FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s FOR SHARE",
        (tenant, session_hash),
    ).fetchone()
    _require(session is not None, "unavailable")
    user, provider, revision, validated, expires, metadata, revoked = session
    active = db.execute(
        "SELECT state,revision FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s FOR SHARE",
        (tenant, provider),
    ).fetchone()
    principal = db.execute(
        "SELECT authorization_revision,access_state,identity_provider_id,"
        + _BINDING
        + " FROM aep.principals WHERE tenant_id=%s AND principal_id=%s FOR SHARE",
        (tenant, user),
    ).fetchone()
    try:
        _text(user)
        _text(provider)
        _integer(revision)
        validated, expires = _instant(validated), _instant(expires)
        _require(
            type(metadata) is dict
            and set(metadata)
            == {"authorization_revision", "recovery_generation", "sensitive_authentication_proof"}
        )
        _require(principal is not None)
        _integer(principal[0])
        _hex(principal[3])
        _text(domain.recovery.recovery_generation)
        _require(
            active == ("active", revision)
            and principal[1] in ("active", "awaiting_assignment")
            and principal[2] == provider
            and revoked is False
        )
        _require(
            type(metadata["authorization_revision"]) is int
            and metadata["authorization_revision"] == principal[0]
        )
        _require(metadata["recovery_generation"] == domain.recovery.recovery_generation)
        _require(
            validated < expires <= token_expiry and expires - validated <= timedelta(seconds=3600)
        )
    except HumanLeaseError:
        raise HumanLeaseError("unavailable") from None
    _require(_clock(db) < expires, "expired")
    matches = db.execute(
        "SELECT " + _COLUMNS + " FROM aep.human_identity_leases WHERE tenant_id=%s "
        "AND (source_session_hash=%s OR source_transaction_hash=%s) LIMIT 2",
        (tenant, session_hash, source_transaction_hash),
    ).fetchall()
    if matches:
        _require(len(matches) == 1, "source_conflict")
        prior = _custody(matches[0], domain)
        _require(
            (
                prior.source_session_hash,
                prior.source_transaction_hash,
                prior.source_purpose,
                prior.original_id_token_expires_at,
            )
            == (session_hash, source_transaction_hash, source_purpose, token_expiry),
            "source_conflict",
        )
        _require(
            _source_matches(db, prior)
            and _publication_storage_matches(db, prior)
            and prior.principal_binding_sha256 == principal[3],
            "unavailable",
        )
        _require(_clock(db) < prior.expires_at, "expired")
        return prior.wire_bytes
    lease = _hex(identifier(), 32)
    wire = _validate_original(
        canonical_json(
            {
                "tenant_id": tenant,
                "user_id": user,
                "lease_id": lease,
                "identity_provider_id": provider,
                "provider_revision": revision,
                "authorization_revision": principal[0],
                "recovery_generation": domain.recovery.recovery_generation,
                "validated_at": _wire_time(validated),
                "expires_at": _wire_time(expires),
            }
        ),
        registry=domain.registry,
    )
    row = (
        tenant,
        lease,
        user,
        session_hash,
        source_transaction_hash,
        source_purpose,
        principal[3],
        provider,
        revision,
        principal[0],
        domain.recovery.recovery_generation,
        validated,
        expires,
        token_expiry,
        wire,
        sha256(wire).hexdigest(),
    )
    original = _custody(row, domain)
    db.execute(
        "INSERT INTO aep.human_identity_leases("
        + _COLUMNS
        + ") VALUES ("
        + ",".join(["%s"] * 16)
        + ")",
        row,
    )
    retained = _custody(_get_original(db, tenant, lease), domain)
    _require(
        retained == original
        and _source_matches(db, retained)
        and _publication_storage_matches(db, retained),
        "unavailable",
    )
    _require(_clock(db) < expires, "expired")
    return retained.wire_bytes


@_database_errors
def read_browser_original(db, domain, *, original_session_hash, application_project_id):
    _hex(original_session_hash)
    _text(application_project_id)
    tenant, _ = _scope(db, domain)
    authority = domain.current_project_authority(
        db, tenant, original_session_hash, application_project_id, content=True
    )
    _require(authority.access_state == "active", "unavailable")
    row = db.execute(
        "SELECT "
        + _COLUMNS
        + " FROM aep.human_identity_leases WHERE tenant_id=%s AND source_session_hash=%s",
        (tenant, original_session_hash),
    ).fetchone()
    _require(row is not None, "unavailable")
    original = _custody(row, domain)
    _require(_source_matches(db, original), "unavailable")
    authority = domain.current_project_authority(
        db, tenant, original_session_hash, application_project_id, content=True
    )
    _require(authority.access_state == "active", "unavailable")
    _require(_clock(db) < original.expires_at, "expired")
    return original.wire_bytes


@_database_errors
def read_corpus_grant_admin_original(db, domain, *, original_session_hash, application_project_id):
    """Read metadata-administration custody; never content, activity or grant-write authority."""
    _hex(original_session_hash)
    _text(application_project_id)
    tenant, _ = _scope(db, domain)
    authority = domain.current_project_authority(
        db, tenant, original_session_hash, application_project_id, content=False
    )
    _require(
        authority.access_state == "active"
        and "project.knowledge.manage" in authority.project_permissions,
        "unavailable",
    )
    row = db.execute(
        "SELECT "
        + _COLUMNS
        + " FROM aep.human_identity_leases WHERE tenant_id=%s AND source_session_hash=%s",
        (tenant, original_session_hash),
    ).fetchone()
    _require(row is not None, "unavailable")
    original = _custody(row, domain)
    _require(_source_matches(db, original), "unavailable")
    authority = domain.current_project_authority(
        db, tenant, original_session_hash, application_project_id, content=False
    )
    _require(
        authority.access_state == "active"
        and "project.knowledge.manage" in authority.project_permissions,
        "unavailable",
    )
    _require(_clock(db) < original.expires_at, "expired")
    return original.wire_bytes


def _snapshot(domain, observed, original, status, reason, facts=None):
    return _snapshot_from_fields(
        (
            1,
            None if original is None else original.wire_bytes,
            None if original is None else original.wire_sha256,
            observed,
        )
        + ((None,) * 7 if facts is None else facts)
        + (status, reason),
        registry=domain.registry,
    )


def _diagnosis(original, observed, principal, provider, recovery, floor):
    if principal[0] < original.authorization_revision:
        return "unavailable", "revision_regression"
    if original.expires_at <= observed:
        return "expired", "expired"
    if provider != ("active", original.provider_revision) or principal[2:] != (
        original.identity_provider_id,
        original.principal_binding_sha256,
    ):
        return "revoked", "provider_changed"
    if principal[1] == "suspended":
        return "revoked", "identity_suspended"
    if recovery != original.recovery_generation:
        return "revoked", "recovery_required"
    if original.authorization_revision < floor.minimum_authorization_revision:
        return "revoked", "explicit_revocation"
    return "current", None


@_database_errors
def read_identity_snapshot(db, domain, *, lease_id):
    _hex(lease_id, 32)
    tenant, _ = _scope(db, domain)
    tenant_row = db.execute(
        "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (tenant,)
    ).fetchone()
    observed = _clock(db)
    row = _get_original(db, tenant, lease_id)
    if row is None:
        return _snapshot(domain, observed, None, "unavailable", "missing_original")
    try:
        original = _custody(row, domain)
        _require(_source_matches(db, original), "unavailable")
    except HumanLeaseError:
        return _snapshot(domain, observed, None, "unavailable", "invalid_original")
    provider = db.execute(
        "SELECT state,revision FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s FOR SHARE",
        (tenant, original.identity_provider_id),
    ).fetchone()
    principal = db.execute(
        "SELECT authorization_revision,access_state,identity_provider_id,"
        + _BINDING
        + " FROM aep.principals WHERE tenant_id=%s AND principal_id=%s FOR SHARE",
        (tenant, original.user_id),
    ).fetchone()
    floor_row = db.execute(
        "SELECT tenant_id,user_id,minimum_authorization_revision,source_event_id,tenant_authorization_revision FROM aep.human_lease_revocation_floors WHERE tenant_id=%s AND user_id=%s",
        (tenant, original.user_id),
    ).fetchone()
    current = _get_original(db, tenant, lease_id)
    observed = _clock(db)
    if current != row or not _source_matches(db, original):
        return _snapshot(domain, observed, None, "unavailable", "invalid_original")
    try:
        _require(
            type(principal) is tuple
            and len(principal) == 4
            and type(provider) is tuple
            and len(provider) == 2
            and floor_row is not None
            and type(tenant_row) is tuple
            and len(tenant_row) == 1
        )
        _integer(principal[0])
        _integer(tenant_row[0])
        _enum(principal[1], ("active", "awaiting_assignment", "suspended"))
        _text(principal[2])
        _hex(principal[3])
        _enum(provider[0], ("draft", "tested", "active", "disabled", "retired"))
        _integer(provider[1])
        recovery = _text(domain.recovery.recovery_generation)
    except (HumanLeaseError, AttributeError):
        return _snapshot(domain, observed, original, "unavailable", "missing_current")
    try:
        floor = _floor_from_row(floor_row)
        denials = db.execute(
            denial_select()
            + " WHERE d.tenant_id=%s AND d.user_id=%s AND d.group_id IS NULL AND d.record->>'operation'='revoke_access_user_sessions' ORDER BY ((d.record->>'principal_authorization_revision')::bigint) DESC,d.event_id LIMIT 2",
            (tenant, original.user_id),
        ).fetchall()
        _require(
            floor.tenant_id == tenant
            and floor.user_id == original.user_id
            and floor.minimum_authorization_revision <= principal[0]
            and floor.tenant_authorization_revision <= tenant_row[0]
        )
        if not denials:
            _require(floor.minimum_authorization_revision == 0)
        else:
            event, p_revision, t_revision, valid = denials[0]
            _require(
                valid is True
                and all(d[3] is True for d in denials)
                and (len(denials) == 1 or denials[1][1] != p_revision)
            )
            _require(
                (
                    floor.source_event_id,
                    floor.minimum_authorization_revision,
                    floor.tenant_authorization_revision,
                )
                == (event, p_revision, t_revision)
            )
    except HumanLeaseError:
        return _snapshot(domain, observed, original, "unavailable", "inconsistent_denial")
    observed = _clock(db)
    facts = (
        principal[0],
        principal[1],
        provider[0],
        provider[1],
        recovery,
        floor.minimum_authorization_revision,
        floor.source_event_id,
    )
    status, reason = _diagnosis(original, observed, principal, provider, recovery, floor)
    return _snapshot(domain, observed, original, status, reason, facts)


@_database_errors
def advance_user_lease_floor(db, *, tenant_id, user_id):
    _text(tenant_id)
    _text(user_id)
    tenant, _ = _scope(db)
    _require(tenant == tenant_id)
    db.execute("SELECT aep.advance_human_lease_floor(%s,%s)", (tenant_id, user_id)).fetchone()
